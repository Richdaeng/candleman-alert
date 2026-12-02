"""시그널을 서버 #매매-시그널 채널로 (12/2 댕이 "내 DM으로 오던 모든 알림은 서버로") — 채널 글 모양 · 운영자 태그 · 못 갈 때 DM 으로 물러섬 · 설정 · 명령.
모두 가짜 디스코드(REST 가짜) — 네트워크 · 토큰 없음."""
import asyncio
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_signal as ts  # noqa: E402
from candleman import __main__ as cli  # noqa: E402
from candleman import bot as botmod  # noqa: E402
from candleman import config, store  # noqa: E402
from candleman.app import DM_TELL, App  # noqa: E402
from candleman.bot import Bot, signal_post  # noqa: E402

CH = config.SIGNAL_CHANNEL_DEFAULT
HOOK = ts.CommandTest.hook                              # 가짜 값은 기존 시험 것을 가져다 씀 (웹후크 모양 글자를 새로 안 씀)
RING = {"content": "🔔 BTC 신호\n둘째 줄", "embeds": [{"title": "카드"}], "ring": True}
QUIET = {"content": "📡 BTC 판정", "embeds": [], "ring": False}


class FakeDiscord:
    """Bot._rest 흉내 — 호출을 기록하고, fail 에 든 (방법, 경로 앞부분)은 RuntimeError 로 실패시킴."""

    def __init__(self, fail=(), guilds=(("G1", "11"), ("G2", "99")), channel_guild="G2"):
        self.calls, self.fail, self.guilds, self.channel_guild = [], list(fail), dict(guilds), channel_guild

    def __call__(self, method, path, body=None, **k):
        self.calls.append((method, path, body))
        if any(method == m and path.startswith(p) for m, p in self.fail):
            raise RuntimeError("디스코드 %s %s 실패: HTTP 403" % (method, path.split("/")[1]))
        if method == "GET" and path == "/channels/%s" % CH:
            return {"id": CH, "guild_id": self.channel_guild}
        if method == "GET" and path == "/users/@me/guilds":
            return [{"id": g} for g in self.guilds]
        if method == "GET" and path.startswith("/guilds/"):
            return {"owner_id": self.guilds[path.split("/")[2]]}
        if method == "POST" and path == "/users/@me/channels":
            return {"id": "dm%s" % body["recipient_id"]}
        if method == "POST" and path.endswith("/messages"):
            return {"id": "m1"}
        raise AssertionError("모르는 호출: %s %s" % (method, path))

    def run(self, msg, channel=CH, token="t"):
        with mock.patch.object(Bot, "_rest", self), mock.patch.object(store, "log"):
            return signal_post(token, msg, channel)

    def posts(self):
        return [(p, b) for m, p, b in self.calls if m == "POST" and p.endswith("/messages")]


class ChannelPostTest(unittest.TestCase):
    def test_ring_goes_to_the_channel_and_tags_only_the_channels_server_owner(self):
        f = FakeDiscord()
        self.assertEqual(f.run(RING), ("channel", None))
        self.assertEqual(f.posts(), [("/channels/%s/messages" % CH, {"content": "🔔 BTC 신호 <@99>\n둘째 줄", "embeds": [{"title": "카드"}],
                                                                       "allowed_mentions": {"parse": [], "users": ["99"]}})])
        self.assertNotIn(("POST", "/users/@me/channels"), [(m, p) for m, p, _ in f.calls])      # DM 은 안 열림

    def test_quiet_post_has_no_tag_and_no_phone_alert(self):
        f = FakeDiscord()
        self.assertEqual(f.run(QUIET), ("channel", None))
        self.assertEqual(f.posts()[0][1], {"content": "📡 BTC 판정", "embeds": [], "allowed_mentions": {"parse": []}, "flags": 4096})

    def test_owner_comes_from_the_channels_server_not_from_every_server(self):
        f = FakeDiscord(guilds=(("G1", "11"), ("G2", "99")))        # 서버 둘 · 주인이 다름 — 옛 dm_owner 는 여기서 못 보냄
        f.run(RING)
        self.assertNotIn("/users/@me/guilds", [p for _, p, _ in f.calls])
        self.assertIn("<@99>", f.posts()[0][1]["content"])

    def test_nobody_else_can_be_pinged_from_the_post(self):
        evil = {"content": "@everyone @here <@5> 신호", "embeds": [], "ring": True}
        body = FakeDiscord(); body.run(evil)
        mentions = body.posts()[0][1]["allowed_mentions"]
        self.assertEqual(mentions, {"parse": [], "users": ["99"]})           # parse 가 비어 있어 @everyone · 글 속 <@5> 는 안 울림

    def test_the_original_message_is_not_changed(self):
        msg = dict(RING)
        FakeDiscord().run(msg)
        self.assertEqual(msg["content"], "🔔 BTC 신호\n둘째 줄")


class FallbackTest(unittest.TestCase):
    def test_channel_post_refused_falls_back_to_the_owner_dm_with_the_same_post(self):
        f = FakeDiscord(fail=[("POST", "/channels/%s/messages" % CH)])
        where, why = f.run(RING)
        self.assertEqual(where, "dm")
        self.assertIn("403", why)
        dm = [(p, b) for p, b in f.posts() if p.startswith("/channels/dm")]
        self.assertEqual(dm[0][0], "/channels/dm99/messages")                 # 채널 서버의 주인에게
        self.assertEqual(dm[0][1]["content"], "🔔 BTC 신호 <@99>\n둘째 줄")
        self.assertNotIn("/users/@me/guilds", [p for _, p, _ in f.calls])   # 주인을 이미 알아 서버를 안 훑음

    def test_channel_unreadable_falls_back_to_the_old_owner_search(self):
        f = FakeDiscord(fail=[("GET", "/channels/")], guilds=(("G1", "99"),))
        self.assertEqual(f.run(RING)[0], "dm")
        self.assertIn("/users/@me/guilds", [p for _, p, _ in f.calls])
        self.assertEqual(f.posts()[-1][0], "/channels/dm99/messages")

    def test_old_search_still_refuses_two_owners_when_the_channel_is_unknown(self):
        f = FakeDiscord(fail=[("GET", "/channels/")], guilds=(("G1", "99"), ("G2", "77")))
        with self.assertRaises(RuntimeError):
            f.run(RING)
        self.assertEqual(f.posts(), [])                                      # 엉뚱한 사람에게 안 감

    def test_both_fail_raises_so_the_caller_retries(self):
        f = FakeDiscord(fail=[("POST", "/channels/%s/messages" % CH), ("POST", "/users/@me/channels")])
        with self.assertRaises(RuntimeError):
            f.run(RING)

    def test_off_is_exactly_the_old_dm_path(self):
        f = FakeDiscord(guilds=(("G1", "99"),))
        self.assertEqual(f.run(RING, channel=None), ("dm", None))
        self.assertNotIn("/channels/%s" % CH, [p for _, p, _ in f.calls])
        self.assertEqual(f.posts(), [("/channels/dm99/messages", {"content": "🔔 BTC 신호 <@99>\n둘째 줄", "embeds": [{"title": "카드"}],
                                                                  "allowed_mentions": {"parse": [], "users": ["99"]}})])


class AppSendTest(unittest.TestCase):
    def app(self, hooks=(), channel=CH, token="t"):
        app = App.__new__(App)
        app.d = ts.Q(list(hooks))
        app.state = {}
        app.cfg = {"bot_token": token, "signal_channel": channel}
        return app

    def send(self, app, outcome):
        """outcome: ("channel", None) · ("dm", 까닭) · 예외 객체. 돌려줌: signal_post 가 받은 인자들."""
        seen = []

        def post(token, msg, channel=None):
            seen.append((token, msg["content"], channel))
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        with mock.patch.object(botmod, "signal_post", post), mock.patch.object(store, "log"):
            asyncio.run(app._signal_send({"content": "c", "embeds": [], "ring": True}))
        return seen

    def test_goes_to_the_channel_with_the_configured_number_and_stays_quiet_in_status(self):
        app = self.app()
        self.assertEqual(self.send(app, ("channel", None)), [("t", "c", CH)])
        self.assertEqual(app.d.sent, [])

    def test_off_passes_no_channel(self):
        self.assertEqual(self.send(self.app(channel=None), ("dm", None)), [("t", "c", None)])

    def test_webhook_keeps_a_quiet_copy_as_before(self):
        app = self.app(["signal"])
        self.send(app, ("channel", None))
        self.assertEqual(app.d.sent, [("signal", "c", [])])

    def test_channel_down_tells_status_once_after_three_in_a_row_then_resets_when_it_works(self):
        app = self.app()
        for _ in range(DM_TELL + 2):
            self.send(app, ("dm", "디스코드 POST channels 실패: HTTP 403"))
        tells = [s for s in app.d.sent if s[0] == "status"]
        self.assertEqual(len(tells), 1)                                       # 세 번째에 한 번만
        self.assertIn("#매매-시그널", tells[0][1])
        self.assertIn("HTTP 403", tells[0][1])
        self.send(app, ("channel", None))                                     # 채널이 돌아옴 → 횟수 0
        for _ in range(DM_TELL):
            self.send(app, ("dm", "HTTP 403"))
        self.assertEqual(len([s for s in app.d.sent if s[0] == "status"]), 2)

    def test_dm_only_mode_does_not_count_as_a_channel_failure(self):
        app = self.app(channel=None)
        for _ in range(DM_TELL + 1):
            self.send(app, ("dm", None))
        self.assertEqual(app.d.sent, [])

    def test_everything_failing_raises_without_a_webhook_and_tells_status_on_the_third(self):
        app = self.app()
        for i in range(DM_TELL):
            with self.assertRaises(RuntimeError):
                self.send(app, RuntimeError("HTTP 403"))
        self.assertEqual([s[0] for s in app.d.sent], ["status"])

    def test_everything_failing_with_a_webhook_does_not_raise_and_still_leaves_the_copy(self):
        app = self.app(["signal"])
        self.send(app, RuntimeError("HTTP 403"))
        self.assertEqual(app.d.sent, [("signal", "c", [])])


class ConfigChannelTest(unittest.TestCase):
    base = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "DISCORD_WEBHOOK_TRADE": HOOK}

    def load(self, **extra):
        with mock.patch.object(config, "read_env", return_value=dict(self.base, **extra)):
            return config.load()["signal_channel"]

    def test_default_is_the_server_channel(self):
        self.assertEqual(self.load(), "1577588027520319488")
        self.assertEqual(self.load(SIGNAL_CHANNEL_ID=""), "1577588027520319488")

    def test_zero_or_off_turns_the_channel_off(self):
        for v in ("0", "off", "OFF", "none"):
            self.assertIsNone(self.load(SIGNAL_CHANNEL_ID=v), v)

    def test_another_channel_number_is_used(self):
        self.assertEqual(self.load(SIGNAL_CHANNEL_ID=" 1234567890123456789 "), "1234567890123456789")

    def test_bad_values_are_refused(self):
        for v in ("잡탕", "123", "12345678901234567x", "1" * 25, "１２３４５６７８９０１２３４５６７８９"):
            with self.assertRaises(config.ConfigError, msg=v):
                self.load(SIGNAL_CHANNEL_ID=v)


class CommandChannelTest(unittest.TestCase):
    msg = {"content": "머리", "embeds": [{"title": "카드"}], "ring": True}

    def run_it(self, cfg, args, outcome=("channel", None)):
        sent, out = [], []
        with mock.patch.object(ts.signalbot, "build", return_value=self.msg), mock.patch.object(ts.ipobot, "build", return_value=(self.msg, {"pending": [1]})), \
                mock.patch.object(store, "load_state", return_value={}), mock.patch.object(store, "save_state", side_effect=AssertionError("저장하면 안 됨")), \
                mock.patch.object(botmod, "signal_post", lambda tok, m, channel=None: sent.append((m["content"], channel)) or outcome), \
                mock.patch("builtins.print", lambda *a: out.append(" ".join(str(x) for x in a))):
            code = cli._signal(dict({"hooks": {}, "ipo": True}, **cfg), args)
        return code, sent, " ".join(out)

    def test_signal_goes_to_the_channel_and_says_so(self):
        code, sent, text = self.run_it({"bot_token": "t", "signal_channel": CH}, ["btc"])
        self.assertEqual((code, sent), (0, [("머리", CH)]))
        self.assertIn("#매매-시그널", text)

    def test_signal_test_goes_to_the_channel_with_the_tag(self):
        code, sent, text = self.run_it({"bot_token": "t", "signal_channel": CH}, ["test"])
        self.assertEqual((code, sent[0][1]), (0, CH))
        self.assertIn("태그", sent[0][0] + text)

    def test_signal_falls_back_and_tells_why(self):
        code, sent, text = self.run_it({"bot_token": "t", "signal_channel": CH}, ["btc"], outcome=("dm", "HTTP 403"))
        self.assertEqual(code, 0)
        self.assertIn("개인 메시지", text)
        self.assertIn("HTTP 403", text)

    def test_signal_with_the_channel_off_is_the_old_dm_text(self):
        code, sent, text = self.run_it({"bot_token": "t", "signal_channel": None}, ["btc"], outcome=("dm", None))
        self.assertEqual((code, sent), (0, [("머리", None)]))
        self.assertIn("나에게만 개인 메시지로", text)
        self.assertNotIn("#매매-시그널", text)


if __name__ == "__main__":
    unittest.main()
