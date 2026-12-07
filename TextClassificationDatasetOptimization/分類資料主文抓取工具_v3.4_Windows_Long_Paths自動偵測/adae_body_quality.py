"""Conservative, deterministic body-quality signals; not semantic/rights verification."""
from dataclasses import dataclass
import re

# Match whole UI lines, not keywords embedded in actual article sentences.
_NAV = re.compile(
    r"(?:home|menu|main menu|search|close search|log ?in|sign in|sign up|"
    r"register|subscribe|newsletter|share|follow us|read more|related (?:news|articles|stories)|"
    r"latest news|contact us|privacy policy|terms of use|cookie settings|"
    r"首頁|主選單|選單|導覽|登入|登錄|會員登入|加入會員|註冊|搜尋|搜索|站內搜尋|"
    r"全文檢索|檢索|語言|會員服務|企業合作|服務引擎|最新消息|相關新聞|延伸閱讀|"
    r"推薦文章|訂閱|分享|聯絡我們|隱私權政策|返回首頁|en|繁|简|簡|go|mail)"
    r"[：:。.!！…]*", re.I)
_SENTENCE = re.compile(r"[。！？!?；;]|[.!?](?:\s|$)")
_RESTRICTED = re.compile(
    r"^(?:請(?:先)?登入(?:後|以)繼續閱讀|登入後才能閱讀|訂閱後繼續閱讀|"
    r"僅限訂閱會員閱讀|請完成驗證以繼續|請驗證您不是機器人)[。！!：:]*$")


@dataclass(frozen=True)
class BodyQuality:
    usable: bool
    suspect: bool
    effective_chars: int
    noise_chars: int
    short_line_ratio: float
    navigation_lines: int
    reason: str

    @property
    def rank(self):
        # Prefer normal over suspect, then effective content adjusted for noise.
        return (self.usable, not self.suspect,
                self.effective_chars - self.noise_chars, self.effective_chars)


def assess_body(body: str, min_chars: int) -> BodyQuality:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    nav = [line for line in lines if _NAV.fullmatch(line.lstrip("• ").strip())]
    noise = sum(map(len, nav))
    short_ratio = sum(len(line) <= 20 for line in lines) / max(1, len(lines))
    effective = sum(len(line) for line in lines if not _NAV.fullmatch(line.lstrip("• ").strip()))
    total = effective + noise
    nav_ratio = len(nav) / max(1, len(lines))
    prose = sum(len(line) for line in lines if len(line) >= 35 and _SENTENCE.search(line))
    if any(_RESTRICTED.fullmatch(line) for line in lines) and total < 3000:
        return BodyQuality(False, True, effective, noise, short_ratio, len(nav), "ACCESS_NOTICE")
    if len(body.strip()) < min_chars or effective < min_chars:
        return BodyQuality(False, True, effective, noise, short_ratio, len(nav), "INSUFFICIENT_BODY")
    # Several independent signals required: legitimate tables/lists must not be
    # rejected merely because they lack punctuation or have many short lines.
    if len(nav) >= 3 and nav_ratio >= .20 and short_ratio >= .70 and prose < min_chars:
        return BodyQuality(False, True, effective, noise, short_ratio, len(nav), "NAVIGATION_DOMINANT")
    suspect = len(nav) >= 3 and (nav_ratio >= .12 or noise / max(1, total) >= .08)
    return BodyQuality(True, suspect, effective, noise, short_ratio, len(nav),
                       "MIXED_NAVIGATION" if suspect else "BODY_CANDIDATE")
