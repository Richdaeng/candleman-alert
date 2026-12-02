"""설정 파일(.env) 읽기. 키와 웹후크 주소는 이 파일에만 두고, 코드 · 저장소 · 기록에는 넣지 않습니다."""
import os
import stat
from decimal import Decimal, InvalidOperation

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(HERE, ".env")
DATA_DIR = os.path.join(HERE, "data")
WEBHOOK_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")
PING_DEFAULT = "trade,positions,summary,briefing"      # 글마다 @everyone 으로 울리는 채널 (10/26 댕이)
PING_CHANNELS = ("trade", "positions", "summary", "briefing", "symbols", "journal")   # #봇-상태(status)는 넣을 수 없음
SIGNAL_CHANNEL_DEFAULT = "1577588027520319488"          # 「캔들맨의 잡탕 서버」#매매-시그널 (12/2 댕이 "내 DM으로 오던 모든 알림은 서버로") · 채널 번호는 비밀이 아님


class ConfigError(Exception):
    pass


def read_env(path=ENV_PATH):
    if not os.path.exists(path):
        raise ConfigError("설정 파일이 없어요: %s (.env.example 을 복사해 만들어 주세요)" % path)
    if os.name == "posix":                     # 폰(Termux)에서는 나만 읽게 (rw-------)
        mode = stat.S_IMODE(os.stat(path).st_mode)
        if mode & 0o077:
            os.chmod(path, 0o600)
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load(path=ENV_PATH):
    e = read_env(path)
    need = ["BINANCE_API_KEY", "BINANCE_API_SECRET", "DISCORD_WEBHOOK_TRADE"]
    miss = [k for k in need if not e.get(k)]
    if miss:
        raise ConfigError("설정 파일에 빠진 값: " + ", ".join(miss))
    hooks = {"trade": e["DISCORD_WEBHOOK_TRADE"]}
    hooks["summary"] = e.get("DISCORD_WEBHOOK_SUMMARY") or hooks["trade"]
    hooks["status"] = e.get("DISCORD_WEBHOOK_STATUS") or hooks["summary"]
    if e.get("DISCORD_WEBHOOK_SYMBOLS"):               # 있으면 처음 거래한 종목을 #종목설명에 소개
        hooks["symbols"] = e["DISCORD_WEBHOOK_SYMBOLS"]
    if e.get("DISCORD_WEBHOOK_POSITIONS"):             # 있으면 포지션이 바뀔 때마다 #현재포지션에 지금 포지션 카드
        hooks["positions"] = e["DISCORD_WEBHOOK_POSITIONS"]
    if e.get("DISCORD_WEBHOOK_BRIEFING"):              # 있으면 매일 아침 #일일-경제-브리핑
        hooks["briefing"] = e["DISCORD_WEBHOOK_BRIEFING"]
    if e.get("DISCORD_WEBHOOK_JOURNAL"):               # 있으면 /일지를 #매매일지(글은 운영자만 쓰는 채널)에 (없으면 #봇-상태)
        hooks["journal"] = e["DISCORD_WEBHOOK_JOURNAL"]
    if e.get("DISCORD_WEBHOOK_SIGNAL"):                # 있으면 BTC · 신규 추격 신호를 비공개 #봇-시그널에도 조용히 남김 (알림은 봇 DM)
        hooks["signal"] = e["DISCORD_WEBHOOK_SIGNAL"]
    for name, url in hooks.items():
        if not url.startswith(WEBHOOK_PREFIXES):
            raise ConfigError("%s 웹후크 주소가 디스코드 주소가 아니에요 (https://discord.com/api/webhooks/ 로 시작해야 함)" % name)
    hour = _hour(e, "SUMMARY_HOUR", "22")
    os.makedirs(DATA_DIR, exist_ok=True)
    return {"key": e["BINANCE_API_KEY"], "secret": e["BINANCE_API_SECRET"], "hooks": hooks, "summary_hour": hour,
            "bot_token": e.get("DISCORD_BOT_TOKEN") or None,              # 있으면 /포지션 명령 봇을 켬
            "command_channel": e.get("DISCORD_COMMAND_CHANNEL") or "잡담방",
            "community": e.get("COMMUNITY", "1").strip() != "0",         # 봇의 #규칙 입장 · 레벨 · 도배 처리 (0 이면 끔)
            "ping": _ping(e),                                             # 글마다 @everyone 을 붙이는 채널들
            "signal_channel": _signal_channel(e),                         # 시그널(BTC · 신규 추격)을 보낼 서버 채널 번호 (None 이면 옛처럼 운영자 DM)
            "auto_update": e.get("AUTO_UPDATE", "1").strip() != "0",      # 매일 stable 판 확인 (0 이면 끔)
            "spot": e.get("SPOT", "1").strip() != "0",                    # 현물 체결 알림 · 보유 (0 이면 끔)
            "ipo": e.get("IPO", "0").strip() == "1",                      # 신규 추격(코스닥 신규주) 신호 (11/15부터 기본: 끔 · 1 이면 켬)
            "briefing_hour": _hour(e, "BRIEFING_HOUR", "8"),              # 아침 경제 브리핑 시각
            "briefing_url": e.get("BRIEFING_URL") or None,               # 브리핑 글을 받는 곳 (기본: GitHub candleman-briefing)
            "start_usd": _money(e, "START_USD", "7800"),                  # 수익률 기준 시작 금액 (10/21 댕이: $7,800 으로 시작 · 0 이면 끔)
            "start_year": _year(e, "START_YEAR", "2026"),                 # 그 금액이 기준인 해. 다음 해부터는 1월 1일 0시의 전체 자산
            "update_hour": _hour(e, "UPDATE_HOUR", "5")}


def _signal_channel(e):
    """SIGNAL_CHANNEL_ID → 시그널을 보낼 서버 채널 번호. 없으면 기본 채널 · 0 · off 면 끔(None → 운영자 DM · 되돌리기 스위치)."""
    raw = (e.get("SIGNAL_CHANNEL_ID") or "").strip()
    if not raw:
        return SIGNAL_CHANNEL_DEFAULT
    if raw.lower() in ("0", "off", "none"):
        return None
    if not (raw.isascii() and raw.isdigit() and 17 <= len(raw) <= 20):
        raise ConfigError("SIGNAL_CHANNEL_ID 는 디스코드 채널 번호(숫자 17 ~ 20자리)여야 해요. 운영자 DM 으로 되돌리려면 0")
    return raw


def _ping(e):
    """PING_EVERYONE=trade,positions,… → 채널 이름들. 0 · off · 빈 값이면 아무 데도 안 울림."""
    raw = (e.get("PING_EVERYONE", PING_DEFAULT) or "").strip().lower()
    if raw in ("", "0", "off", "none"):
        return ()
    names = tuple(dict.fromkeys(s.strip() for s in raw.split(",") if s.strip()))
    bad = [n for n in names if n not in PING_CHANNELS]
    if bad:
        raise ConfigError("PING_EVERYONE 에 모르는 채널: %s (넣을 수 있는 것: %s)" % (", ".join(bad), ", ".join(PING_CHANNELS)))
    return names


def _year(e, key, default):
    try:
        y = int((e.get(key) or default).strip())
    except ValueError:
        raise ConfigError("%s 는 연도여야 해요 (예: %s=2026)" % (key, key)) from None
    if not 2000 <= y <= 2100:
        raise ConfigError("%s 는 연도여야 해요 (예: %s=2026)" % (key, key))
    return y


def _money(e, key, default):
    """달러 금액 하나 (쉼표 · $ 는 무시). 0 이하면 None — 그 기능을 끔."""
    raw = (e.get(key) or default).replace(",", "").replace("$", "").strip()
    try:
        v = Decimal(raw)
    except InvalidOperation:
        raise ConfigError("%s 는 달러 금액이어야 해요 (예: %s=7800)" % (key, key)) from None
    return v if v > 0 else None


def _hour(e, key, default):
    try:
        h = int(e.get(key, default))
    except ValueError:
        raise ConfigError("%s 는 0 ~ 23 숫자여야 해요" % key)
    if not 0 <= h <= 23:
        raise ConfigError("%s 는 0 ~ 23 숫자여야 해요" % key)
    return h
