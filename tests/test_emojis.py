import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from misskey_core import (
    ConfigError,
    Emoji,
    EmojiCache,
    EmojiFetchError,
    MisskeyClient,
    config_from_dict,
    find_emojis,
    format_catalog,
    load_emojis,
    normalize_emojis,
    validate_reaction,
    validate_text,
)

RAW = [
    {"name": "ablobcatreachflip", "category": "blob", "aliases": ["reach"], "url": "https://example.com/a.png"},
    {"name": "blackcat_lovelove", "category": "blackcat", "aliases": [], "url": "https://example.com/b.png"},
    {"name": "sekinaClap", "category": "sekina", "aliases": [], "url": "https://example.com/c.png"},
    {"name": "no_category", "aliases": [], "url": "https://example.com/d.png"},
    {
        "name": "nsfw_thing",
        "category": "meme",
        "aliases": [],
        "url": "https://example.com/e.png",
        "isSensitive": True,
        "localOnly": True,
        "roleIdsThatCanBeUsedThisEmojiAsReaction": ["role1"],
    },
]


def make_emojis():
    return normalize_emojis(RAW)


class FakeClient:
    """Stand-in for MisskeyClient.fetch_emojis_raw."""

    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = 0

    def fetch_emojis_raw(self):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return self.response


class TestNormalize(unittest.TestCase):
    def test_full_entry(self):
        emoji = make_emojis()[0]
        self.assertEqual(emoji.name, "ablobcatreachflip")
        self.assertEqual(emoji.category, "blob")
        self.assertEqual(emoji.aliases, ("reach",))
        self.assertEqual(emoji.url, "https://example.com/a.png")
        self.assertFalse(emoji.is_sensitive)
        self.assertFalse(emoji.local_only)
        self.assertEqual(emoji.role_ids_reaction, ())
        self.assertEqual(emoji.use_in_text, ":ablobcatreachflip:")
        self.assertEqual(emoji.use_as_reaction, ":ablobcatreachflip:")
        self.assertFalse(emoji.reaction_restricted)
        self.assertIsNone(emoji.restriction_note())

    def test_missing_optional_fields(self):
        emoji = make_emojis()[3]
        self.assertEqual(emoji.name, "no_category")
        self.assertIsNone(emoji.category)

    def test_restriction_metadata(self):
        emoji = make_emojis()[4]
        self.assertTrue(emoji.is_sensitive)
        self.assertTrue(emoji.local_only)
        self.assertTrue(emoji.role_restricted)
        self.assertTrue(emoji.reaction_restricted)
        self.assertEqual(emoji.restriction_note(), "sensitive, role-restricted")

    def test_malformed_entries_skipped(self):
        raw = [
            "not-a-dict",
            {"category": "blob"},  # no name
            {"name": ""},
            {"name": "has space"},
            {"name": "has:colon"},
            {"name": 42},
            {"name": "ok_name", "aliases": "not-a-list", "category": 7, "url": 9},
            {"name": "ok_name", "category": "dupe"},  # duplicate dropped
            None,
        ]
        emojis = normalize_emojis(raw)
        self.assertEqual([e.name for e in emojis], ["ok_name"])
        self.assertEqual(emojis[0].aliases, ())
        self.assertIsNone(emojis[0].category)
        self.assertIsNone(emojis[0].url)

    def test_non_list_input(self):
        self.assertEqual(normalize_emojis(None), [])
        self.assertEqual(normalize_emojis({"emojis": []}), [])

    def test_roundtrip_dict(self):
        for emoji in make_emojis():
            self.assertEqual(Emoji.from_dict(emoji.to_dict()), emoji)


class TestCache(unittest.TestCase):
    def test_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = EmojiCache(fetched_at=1000.0, emojis=make_emojis())
            path = cache.save(tmp)
            self.assertEqual(path.name, "emojis-cache.json")
            loaded = EmojiCache.load(tmp)
            self.assertEqual(loaded.fetched_at, 1000.0)
            self.assertEqual(loaded.emojis, make_emojis())

    def test_load_missing_or_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(EmojiCache.load(tmp))
            Path(tmp, "emojis-cache.json").write_text("{broken", encoding="utf-8")
            self.assertIsNone(EmojiCache.load(tmp))
            Path(tmp, "emojis-cache.json").write_text(
                json.dumps({"fetched_at": "soon", "emojis": []}), encoding="utf-8"
            )
            self.assertIsNone(EmojiCache.load(tmp))

    def test_freshness(self):
        cache = EmojiCache(fetched_at=1000.0, emojis=[])
        self.assertTrue(cache.is_fresh(1, now=1000.0 + 3599))
        self.assertFalse(cache.is_fresh(1, now=1000.0 + 3600))
        self.assertFalse(cache.is_fresh(0, now=1000.0))


class TestLoadEmojis(unittest.TestCase):
    def test_fetch_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(response={"emojis": RAW})
            emojis, source = load_emojis(client, tmp, ttl_hours=24, now=5000.0)
            self.assertEqual(source, "fetch")
            self.assertEqual(len(emojis), 5)
            self.assertTrue(Path(tmp, "emojis-cache.json").exists())

    def test_fresh_cache_skips_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            EmojiCache(fetched_at=5000.0, emojis=make_emojis()).save(tmp)
            client = FakeClient(exc=AssertionError("must not fetch"))
            emojis, source = load_emojis(client, tmp, ttl_hours=24, now=5001.0)
            self.assertEqual(source, "cache")
            self.assertEqual(client.calls, 0)
            self.assertEqual(len(emojis), 5)

    def test_stale_cache_refetches(self):
        with tempfile.TemporaryDirectory() as tmp:
            EmojiCache(fetched_at=0.0, emojis=[]).save(tmp)
            client = FakeClient(response={"emojis": RAW})
            emojis, source = load_emojis(client, tmp, ttl_hours=1, now=7200.0)
            self.assertEqual(source, "fetch")
            self.assertEqual(len(emojis), 5)

    def test_fetch_failure_falls_back_to_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            EmojiCache(fetched_at=0.0, emojis=make_emojis()).save(tmp)
            client = FakeClient(response={"error": {"status": 500}})
            emojis, source = load_emojis(client, tmp, ttl_hours=1, now=7200.0)
            self.assertEqual(source, "stale-cache")
            self.assertEqual(len(emojis), 5)

    def test_fetch_failure_without_cache_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(exc=ConnectionError("down"))
            with self.assertRaises(EmojiFetchError):
                load_emojis(client, tmp, ttl_hours=24, now=1.0)

    def test_malformed_response_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(response={"unexpected": True})
            with self.assertRaises(EmojiFetchError):
                load_emojis(client, tmp, ttl_hours=24, now=1.0)

    def test_force_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            EmojiCache(fetched_at=5000.0, emojis=[]).save(tmp)
            client = FakeClient(response={"emojis": RAW})
            emojis, source = load_emojis(
                client, tmp, ttl_hours=24, force_refresh=True, now=5001.0
            )
            self.assertEqual(source, "fetch")
            self.assertEqual(len(emojis), 5)


class TestSearch(unittest.TestCase):
    def test_by_name_alias_category(self):
        emojis = make_emojis()
        self.assertEqual([e.name for e in find_emojis(emojis, "reach")], ["ablobcatreachflip"])
        self.assertEqual([e.name for e in find_emojis(emojis, "BLOB")], ["ablobcatreachflip"])
        self.assertEqual([e.name for e in find_emojis(emojis, "clap")], ["sekinaClap"])
        self.assertEqual(find_emojis(emojis, "zzz"), [])

    def test_empty_query_returns_all(self):
        emojis = make_emojis()
        self.assertEqual(find_emojis(emojis, ""), emojis)


class TestCatalog(unittest.TestCase):
    def test_grouped_full_catalog(self):
        text = format_catalog(make_emojis(), max_entries=120)
        self.assertIn("## Available custom emojis", text)
        self.assertIn("Unicode emoji need no listing", text)
        self.assertIn("### blackcat (1)", text)
        self.assertIn("### blob (1)", text)
        self.assertIn("### Uncategorized (1)", text)
        self.assertIn(":ablobcatreachflip:", text)
        # Categories sorted, Uncategorized last.
        self.assertLess(text.index("### blackcat"), text.index("### blob"))
        self.assertLess(text.index("### sekina"), text.index("### Uncategorized"))

    def test_favorites_first(self):
        text = format_catalog(
            make_emojis(),
            max_entries=120,
            favorites=["sekinaClap", "missing_one", "ablobcatreachflip"],
        )
        self.assertIn("### Favorites", text)
        favorites_section = text.split("### Favorites")[1].split("###")[0]
        self.assertLess(
            favorites_section.index(":sekinaClap:"),
            favorites_section.index(":ablobcatreachflip:"),
        )
        self.assertNotIn("missing_one", text)

    def test_restriction_annotation(self):
        text = format_catalog(make_emojis(), max_entries=120)
        self.assertIn(":nsfw_thing: (reaction restricted: sensitive, role-restricted)", text)

    def test_overflow_mode(self):
        many = [Emoji(name=f"e{i:03d}", category="bulk") for i in range(10)]
        many.append(Emoji(name="fav_one", category="bulk"))
        text = format_catalog(many, max_entries=5, favorites=["fav_one"])
        self.assertIn("### Favorites", text)
        self.assertIn(":fav_one:", text)
        self.assertIn("- bulk: 11", text)
        self.assertIn("emojis --search", text)
        self.assertNotIn(":e000:", text)

    def test_deterministic(self):
        emojis = list(reversed(make_emojis()))
        self.assertEqual(
            format_catalog(emojis, max_entries=120),
            format_catalog(make_emojis(), max_entries=120),
        )


class TestValidateText(unittest.TestCase):
    def test_known_tokens_pass(self):
        emojis = make_emojis()
        self.assertEqual(validate_text(emojis, "hi :ablobcatreachflip: !"), [])

    def test_unknown_tokens_reported(self):
        emojis = make_emojis()
        self.assertEqual(
            validate_text(emojis, ":nope: and :also_nope: and :nope:"),
            ["also_nope", "nope"],
        )

    def test_unicode_and_plain_text_ignored(self):
        emojis = make_emojis()
        self.assertEqual(validate_text(emojis, "hello 💜 world"), [])
        self.assertEqual(validate_text(emojis, ""), [])
        self.assertEqual(validate_text(emojis, None), [])

    def test_times_and_ratios_not_flagged(self):
        emojis = make_emojis()
        self.assertEqual(validate_text(emojis, "meet at 12:30, ratio a:b:c"), [])

    def test_edges_and_punctuation(self):
        emojis = make_emojis()
        self.assertEqual(validate_text(emojis, ":sekinaClap:"), [])
        self.assertEqual(validate_text(emojis, "(:sekinaClap:)"), [])
        self.assertEqual(validate_text(emojis, "wow :unknown_one:!"), ["unknown_one"])

    def test_plus_and_hyphen_names(self):
        emojis = [Emoji(name="a+b-c_d")]
        self.assertEqual(validate_text(emojis, ":a+b-c_d:"), [])
        self.assertEqual(validate_text(emojis, ":a+b:"), ["a+b"])


class TestValidateReaction(unittest.TestCase):
    def test_unicode_always_allowed(self):
        self.assertIsNone(validate_reaction(make_emojis(), "❤️"))
        self.assertIsNone(validate_reaction(make_emojis(), "💜"))

    def test_known_custom_allowed(self):
        self.assertIsNone(validate_reaction(make_emojis(), ":sekinaClap:"))

    def test_unknown_custom_rejected(self):
        problem = validate_reaction(make_emojis(), ":nope:")
        self.assertIn("unknown custom emoji", problem)

    def test_restricted_custom_rejected(self):
        problem = validate_reaction(make_emojis(), ":nsfw_thing:")
        self.assertIn("reaction restricted", problem)
        self.assertIn("sensitive", problem)
        self.assertIn("role-restricted", problem)

    def test_bare_word_left_to_server(self):
        self.assertIsNone(validate_reaction(make_emojis(), "kusa"))


class TestClientFetchEmojis(unittest.TestCase):
    def test_fetch_emojis_raw_posts_emojis(self):
        requests = []

        class FakeResponse:
            def read(self):
                return json.dumps({"emojis": RAW}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeOpener:
            def open(self, request, timeout=None):
                requests.append(request)
                return FakeResponse()

        config = config_from_dict(
            {
                "instance": {"host": "misskey.example.com"},
                "account": {"username": "mybot"},
                "owner": {"user_id": "9owner123"},
            },
            base_dir=Path("/tmp/connector"),
        )
        client = MisskeyClient(config, lambda *a: None, opener=FakeOpener())
        result = client.fetch_emojis_raw()
        self.assertEqual(len(result["emojis"]), 5)
        self.assertTrue(requests[0].full_url.endswith("/api/emojis"))
        self.assertEqual(json.loads(requests[0].data.decode("utf-8")), {})


BASE = {
    "instance": {"host": "misskey.example.com"},
    "account": {"username": "mybot"},
    "owner": {"user_id": "9owner123"},
}


class TestEmojiConfig(unittest.TestCase):
    def build(self, emoji_section=None):
        data = json.loads(json.dumps(BASE))
        if emoji_section is not None:
            data["emoji"] = emoji_section
        return config_from_dict(data, base_dir=Path("/tmp/connector"))

    def test_defaults_without_section(self):
        cfg = self.build()
        self.assertTrue(cfg.emoji_enabled)
        self.assertEqual(cfg.emoji_cache_ttl_hours, 24)
        self.assertEqual(cfg.emoji_max_catalog, 120)
        self.assertEqual(cfg.emoji_favorites, [])
        self.assertEqual(cfg.emoji_cache_file.name, "emojis-cache.json")

    def test_full_section(self):
        cfg = self.build(
            {
                "enabled": False,
                "cache_ttl_hours": 1.5,
                "max_catalog": 50,
                "favorites": ["ablobcatreachflip", "sekinaClap"],
            }
        )
        self.assertFalse(cfg.emoji_enabled)
        self.assertEqual(cfg.emoji_cache_ttl_hours, 1.5)
        self.assertEqual(cfg.emoji_max_catalog, 50)
        self.assertEqual(cfg.emoji_favorites, ["ablobcatreachflip", "sekinaClap"])
        self.assertEqual(cfg.to_dict()["emoji"]["favorites"], cfg.emoji_favorites)

    def test_invalid_values(self):
        bad_sections = [
            {"enabled": "yes"},
            {"cache_ttl_hours": -1},
            {"cache_ttl_hours": "24"},
            {"cache_ttl_hours": True},
            {"max_catalog": 0},
            {"max_catalog": 1.5},
            {"max_catalog": True},
            {"favorites": "ablobcatreachflip"},
            {"favorites": ["has space"]},
            {"favorites": [":colon:"]},
            {"favorites": [""]},
            {"favorites": [42]},
        ]
        for section in bad_sections:
            with self.subTest(section=section):
                with self.assertRaises(ConfigError):
                    self.build(section)

    def test_section_must_be_object(self):
        with self.assertRaises(ConfigError):
            self.build("yes")


if __name__ == "__main__":
    unittest.main()
