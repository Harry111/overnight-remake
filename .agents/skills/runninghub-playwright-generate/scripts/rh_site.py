"""RunningHub 网页结构相关的代码全部放在这里。

2026-11-28：egge-bf13 验证工作流画布、Lite/Plus 按钮和 S01_V2 试填读回。
2026-11-29：m4ir-b41c 原窗口验证活动弹窗关闭、任务列表展开和 Plus 按钮可点击，01_V1 试填读回通过。
2026-11-28：xanh-2099 验证「登录领积分」可自动登录并通过账号核对。新导入的画布加载超时后继续加载，在原窗口完成模板、Lite/Plus 和 S01_V2 试填核对。每日积分结果待确认。
2026-11-28：alex-afce 原地复用编辑页，确认每日积分已领、福利弹窗关闭和 CREDIT_TEST_V2 试填通过；xanh-2099 在编辑页实测点击「领取积分」后显示「已领取」。
2026-11-28：Claude 在未登录页面核实：站内路由有 /zh-cn/workspace、/zh-cn/workflow/:id，没有 /zh-cn/login；
  登录状态和用户信息在站内 Pinia 的 user 仓库（isHasUserInfo、userInfo）；
  登录弹窗在点击「登录/注册」后才去加载 Google 登录和人机验证组件，出现得慢，要多等。

标了 CALIBRATE 的地方取决于网站当前的页面结构，需要在真实浏览器里核对一次：
运行 `python -X utf8 rh.py doctor 批次.json`，哪一步失败就只改这里对应的那一处。
调度、账号、日志等其他文件不因网页改版而修改。

每个函数都要做到：不弹系统文件框、不依赖窗口焦点、不用剪贴板，
多个浏览器窗口同时运行时互不干扰。
"""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

from playwright.async_api import Error, TimeoutError as PlaywrightTimeout


BASE = "https://www.runninghub.ai"
LOCALE = "zh-cn"

HOME_URL = f"{BASE}/{LOCALE}"
# 已核实（2026-11-28）：网站没有独立登录页，/zh-cn/login 是 404。登录是首页弹窗，
# 默认是“邮箱 + 验证码”，要先点弹窗左下角的「密码登录」才出现密码框，登录按钮是「立即登录」。
LOGIN_URL = HOME_URL
# 能看到“我的工作流”列表的工作台页面（站内路由表里已核实存在）。
WORKSPACE_URL: str | None = f"{BASE}/{LOCALE}/workspace"
# 首页和编辑页均可从顶栏的「福利」打开福利中心。

WORKFLOW_ID = re.compile(r"/workflow/(\d{6,})")


def editor_url(workflow_id: str) -> str:
    return f"{BASE}/{LOCALE}/workflow/{workflow_id}"


# CALIBRATE: 档位 -> 编辑页上该档位唯一可见的运行按钮 CSS。
RUN_SELECTORS: dict[str, str | None] = {
    "Plus": ':has(> .plus-tags :text-is("Lite/Plus")) > button.run-btn.beveled-btn-left',
    "Standard": None,
}
# CALIBRATE: 只有该档位点运行后还要二次确认时才填写。
CONFIRM_SELECTORS: dict[str, str | None] = {"Plus": None, "Standard": None}

# CALIBRATE: 提交被平台拒绝时，按回执 msg 分类。看到新的提示语就补进来。
# 2026-12-06：任务创建回执的积分不足也会用带下划线的业务标识。
CREDIT_MSG = re.compile(
    r"积分不足|余额不足|算力不足|RH币不足|点数不足|insufficient|not enough"
    r"|\bTASK_CREATE_FAILED_BY_NOT_ENOUGH_POWER_VALUE\b",
    re.I,
)
AUTH_MSG = re.compile(r"登录|未登录|重新登录|token|unauthori[sz]ed|限制|封禁|冻结|forbidden", re.I)

# 登录页上表示“平台明确拒绝”的提示。命中才会删号，宁缺勿滥。CALIBRATE
LOGIN_REJECTED = re.compile(r"密码错误|账号或密码|帐号或密码|账号不存在|限制登录|已被封禁|账号已冻结|账号异常")
# 需要人工完成的验证。
HUMAN_CHECK_TEXT = re.compile(r"安全验证|请完成验证|拖动滑块|人机验证|向右滑动|点击完成验证")
HUMAN_CHECK_FRAME = re.compile(r"captcha|geetest|turing|verify|nc_|slide", re.I)

LOGIN_BUTTON = re.compile(r"^\s*(登\s*录|立即登录|Log ?in|Sign ?in)\s*$", re.I)
IMPORT_BUTTON = re.compile(r"^\s*(导入|导入工作流|Import(?: workflow)?)\s*$", re.I)


def classify_reject(code, msg: str) -> str:
    """区分积分不足、人机验证、登录校验和本条任务的问题。"""
    text = f"{code} {msg or ''}"
    if CREDIT_MSG.search(text):
        return "credits"
    if HUMAN_CHECK_TEXT.search(text) or re.search(r"captcha", text, re.I):
        return "human"
    if AUTH_MSG.search(text) or str(code) in {"401", "403"}:
        return "auth"
    return "job"


# ---------------------------------------------------------------- 窗口标题

_TITLE_JS = r"""
(label) => {
  window.__rhTag = `[${label}] `;
  const fix = () => {
    const tag = window.__rhTag, t = document.title || '';
    if (!t.startsWith(tag)) document.title = tag + t.replace(/^\[[^\]]*\] /, '');
  };
  const start = () => {
    fix();
    if (window.__rhTitleObserver) return;
    let el = document.querySelector('title');
    if (!el) { el = document.createElement('title'); document.head?.appendChild(el); }
    window.__rhTitleObserver = new MutationObserver(fix);
    window.__rhTitleObserver.observe(el, {childList: true, characterData: true, subtree: true});
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}
"""


async def tag_title(context, page, label: str) -> None:
    """窗口标题前加上 [剧集简称 段号 · 账号别名]，没在跑段时只显示 [账号别名]。

    每次调用都会再登记一次初始化脚本；后登记的后执行，所以刷新或跳页后显示的是最新标签。
    """
    await context.add_init_script(f"({_TITLE_JS})({json.dumps(label)})")
    for item in context.pages:
        try:
            await item.evaluate(_TITLE_JS, label)
        except Error:
            pass


# ---------------------------------------------------------------- 登录

NOT_FOUND = re.compile(r"Page Not Fo?u?nd|页面不存在")
LOGIN_MODAL = re.compile(r"登录开始创作|使用 ?Google ?登录")
HEADER_LOGIN = re.compile(r"^\s*(登录|登录\/注册|登录 \/ 注册|登录领积分|Log ?in|Sign ?in)\s*$", re.I)
WORKSPACE_ENTRY = re.compile(r"^\s*(工作台|我的工作流|Workspace)\s*$", re.I)


# 打开页面、等画布和运行按钮这类“准备”步骤统一至少等 90 秒，网慢时不要过早判失败。
PREP_TIMEOUT_MS = 90_000


async def _goto(page, url: str, timeout: int = PREP_TIMEOUT_MS) -> bool:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        await page.wait_for_timeout(2500)
        return True
    except (PlaywrightTimeout, Error):
        return False


async def _visible(page, pattern) -> bool:
    try:
        return await page.get_by_text(pattern).filter(visible=True).count() > 0
    except Error:
        return False


async def is_not_found(page) -> bool:
    return await _visible(page, NOT_FOUND) and not await _visible(page, LOGIN_MODAL)


async def login_modal_open(page) -> bool:
    return await _visible(page, LOGIN_MODAL)


_APP_STATE_JS = r"""
() => {
  const host = document.querySelector('#appVue')
    || [...document.querySelectorAll('body > *, body > * > *')].find(e => e.__vue_app__);
  const pinia = host?.__vue_app__?.config?.globalProperties?.$pinia;
  const user = pinia?._s?.get('user');
  if (!user) return {ready: false};
  const info = user.userInfo || {};
  return {ready: true, loggedIn: !!(user.isHasUserInfo && info.id), info: JSON.stringify(info)};
}
"""


async def app_state(page) -> dict:
    """读站内 Pinia 的 user 仓库：ready 站内状态可读 / loggedIn 已登录 / info 用户信息 JSON。"""
    try:
        return await page.evaluate(_APP_STATE_JS) or {"ready": False}
    except Error:
        return {"ready": False}


async def desktop_size(page) -> None:
    """窄窗口会切成手机版布局，登录入口和运行按钮都不一样，统一用桌面尺寸。"""
    try:
        await page.set_viewport_size({"width": 1920, "height": 1080})
    except Error:
        pass


async def login_state(page) -> str:
    """'in' 已登录 / 'out' 未登录 / 'unknown' 打不开首页或读不到状态。

    已有编辑页先在原地读站内用户状态，避免返回首页后重载画布。
    """
    await desktop_size(page)
    current = urlsplit(page.url)
    if (current.scheme == "https" and current.hostname in {"runninghub.ai", "www.runninghub.ai"}
            and re.fullmatch(rf"/{LOCALE}/workflow/\d{{6,}}/?", current.path)
            and (await app_state(page)).get("loggedIn")):
        return "in"
    if not await _goto(page, HOME_URL) or await is_not_found(page):
        return "unknown"
    ready_rounds = 0
    for _ in range(40):                      # 最多约 20 秒
        state = await app_state(page)
        if state.get("loggedIn"):
            return "in"
        if state.get("ready"):
            ready_rounds += 1
            if ready_rounds >= 10:           # 站内状态可读后再等 5 秒，给用户信息接口返回的时间
                return "out"
        await page.wait_for_timeout(500)
    if await login_modal_open(page) or await page.get_by_text(HEADER_LOGIN).filter(visible=True).count():
        return "out"
    return "unknown"


async def workspace_url(page) -> str | None:
    """工作台地址。优先用 WORKSPACE_URL；没填时从首页的「工作台」入口读取一次并记住。"""
    global WORKSPACE_URL
    if WORKSPACE_URL:
        return WORKSPACE_URL
    if not await _goto(page, HOME_URL):
        return None
    entry = page.get_by_role("link", name=WORKSPACE_ENTRY).filter(visible=True)
    if await entry.count() >= 1:
        href = await entry.first.get_attribute("href")
        if href:
            WORKSPACE_URL = href if href.startswith("http") else BASE + href
            return WORKSPACE_URL
    entry = page.get_by_text(WORKSPACE_ENTRY).filter(visible=True)
    if await entry.count() >= 1:
        before = page.url
        await entry.first.click(timeout=8000)
        for _ in range(15):
            await page.wait_for_timeout(1000)
            for other in page.context.pages:
                if other is not page and other.url.startswith(BASE):
                    url = other.url
                    await other.close()
                    WORKSPACE_URL = url
                    return url
            if page.url != before and not await is_not_found(page):
                WORKSPACE_URL = page.url
                return page.url
    return None


async def goto_workspace(page) -> bool:
    url = await workspace_url(page)
    return bool(url) and await _goto(page, url) and not await is_not_found(page)


async def identity_matches(page, username: str) -> bool | None:
    """核对窗口里登录的就是这个账号。True 一致 / False 不一致 / None 无法判断。

    读站内 user 仓库里的用户信息：包含这个账号即一致；里面有别的邮箱而没有这个账号即不一致。
    """
    state = await app_state(page)
    if not state.get("loggedIn"):
        return None
    info = (state.get("info") or "").lower()
    if username.lower() in info:
        return True
    if re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", info):
        return False
    return None


async def needs_human(page) -> bool:
    if await _visible(page, HUMAN_CHECK_TEXT):
        return True
    for frame in page.frames:
        if frame == page.main_frame or not HUMAN_CHECK_FRAME.search(frame.url or ""):
            continue
        try:
            if await (await frame.frame_element()).is_visible():
                return True
        except Error:
            continue
    return False


async def _login_form_shown(page) -> bool:
    if await login_modal_open(page):
        return True
    try:
        return (await page.locator("input[type=password]").filter(visible=True).count() > 0
                or await page.get_by_text("密码登录", exact=True).filter(visible=True).count() > 0)
    except Error:
        return False


async def _feedback_text(page) -> str:
    """只读提示类区域（弹窗、全局提示、表单报错），避免把首页的宣传文字当成登录结果。"""
    try:
        parts = await page.locator(
            ".ant-message, .ant-notification, .ant-modal, [role=dialog], .ant-form-item-explain"
        ).all_inner_texts()
        return " ".join(parts)
    except Error:
        return ""


async def login(page, username: str, password: str) -> tuple[str, str]:
    """在首页登录弹窗里用“密码登录”登录。返回 (结果, 说明)。

    结果：ok 已登录 / human 人机验证（会删号） / rejected 平台明确拒绝（会删号）/ unknown 其他情况（不删号）。
    弹窗在点击后才加载 Google 登录和人机验证组件，所以点击后最多等 12 秒，没出来再点一次。
    """
    await desktop_size(page)
    if not await _goto(page, HOME_URL):
        return "unknown", "首页打不开"
    for _ in range(6):                       # 有时首页会自己弹出登录窗口
        if await _login_form_shown(page):
            break
        await page.wait_for_timeout(500)
    attempt = 0
    while not await _login_form_shown(page) and attempt < 2:
        attempt += 1
        opener = page.get_by_role("button", name=HEADER_LOGIN).filter(visible=True)
        if not await opener.count():
            opener = page.get_by_text(HEADER_LOGIN).filter(visible=True)
        if not await opener.count():
            return "unknown", "首页上没找到「登录/注册」按钮"
        await opener.first.click(timeout=8000)
        for _ in range(24):
            await page.wait_for_timeout(500)
            if await _login_form_shown(page):
                break
    if not await _login_form_shown(page):
        return "unknown", "点了两次「登录/注册」，各等 12 秒，登录窗口都没有出现"

    pass_box = page.locator("input[type=password]").filter(visible=True)
    if not await pass_box.count():
        switch = page.get_by_text("密码登录", exact=True).filter(visible=True)
        if await switch.count():
            await switch.first.click(timeout=5000)
        try:
            await pass_box.first.wait_for(state="visible", timeout=10000)
        except (PlaywrightTimeout, Error):
            return "unknown", "点了「密码登录」后仍没有密码框"
    user_box = page.locator(
        "input[type=email], input[placeholder*=邮箱], input[placeholder*=账号], input[placeholder*=帐号],"
        "input[placeholder*=mail i], input[name*=email i], input[name*=user i]"
    ).filter(visible=True)
    if await user_box.count() < 1 or await pass_box.count() != 1:
        return "unknown", f"输入框数量不对（账号框 {await user_box.count()} 个，密码框 {await pass_box.count()} 个）"
    await user_box.first.fill(username, timeout=8000)
    await pass_box.fill(password, timeout=8000)

    messages: list[str] = []

    async def collect(response):
        if "login" in response.url.lower() and response.request.method == "POST":
            try:
                data = await response.json()
                messages.append(str(data.get("msg") or data.get("message") or ""))
            except Exception:
                pass

    page.on("response", collect)
    try:
        button = page.get_by_role("button", name=LOGIN_BUTTON).filter(visible=True)
        if await button.count() < 1:
            return "unknown", "没找到「立即登录」按钮"
        await button.first.click(timeout=8000)
        for _ in range(50):                  # 最多约 25 秒
            await page.wait_for_timeout(500)
            if await needs_human(page):
                return "human", "需要人工完成验证"
            if (await app_state(page)).get("loggedIn"):
                return "ok", ""
            hit = LOGIN_REJECTED.search(" ".join(messages) + " " + await _feedback_text(page))
            if hit:
                return "rejected", hit.group(0)
    finally:
        page.remove_listener("response", collect)
    state = await login_state(page)
    if state == "in":
        return "ok", ""
    detail = " ".join(m for m in messages if m)[:80]
    return "unknown", "点了登录后仍是未登录状态" + (f"（接口提示：{detail}）" if detail else "")


# ---------------------------------------------------------------- 工作流

async def list_workflow_ids(page) -> dict[str, str]:
    """工作区里能看到的工作流：{编号: 卡片文字}。CALIBRATE: 卡片不是链接时改这里。"""
    try:
        rows = await page.eval_on_selector_all(
            "a[href*='/workflow/']", "els => els.map(e => [e.href, e.innerText || ''])")
    except Error:
        return {}
    found = {}
    for href, text in rows:
        match = WORKFLOW_ID.search(href)
        if match:
            found[match.group(1)] = text.strip()
    return found


async def find_existing_workflow(page, name: str) -> str | None:
    """该账号工作区里已有同名工作流时返回编号，避免重复导入。"""
    if not await goto_workspace(page):
        return None
    for workflow_id, text in (await list_workflow_ids(page)).items():
        if name in text:
            return workflow_id
    return None


def _fresh_workflow_id(candidate: str, before: set[str], started_ms: int) -> bool:
    # 2026-12-01：导入曾误取两至三天前的编号。实测本批编号为 Snowflake，
    # 高位换算出的时间与提交日志一致；保留两分钟时钟差。
    if candidate in before or not re.fullmatch(r"\d{19}", candidate):
        return False
    created_ms = (int(candidate) >> 22) + 1288834974657
    return started_ms - 120_000 <= created_ms <= int(time.time() * 1000) + 120_000


async def _new_workflow_id(page, before: set[str], captured: list[str], started_ms: int,
                           seconds: int = 90) -> str | None:
    for _ in range(seconds):
        match = WORKFLOW_ID.search(page.url)
        if match and _fresh_workflow_id(match.group(1), before, started_ms):
            return match.group(1)
        for other in page.context.pages:
            match = WORKFLOW_ID.search(other.url)
            if match and _fresh_workflow_id(match.group(1), before, started_ms):
                if other is not page:
                    await other.close()
                return match.group(1)
        for candidate in captured:
            if _fresh_workflow_id(candidate, before, started_ms):
                return candidate
        await page.wait_for_timeout(1000)
    return None


async def import_workflow(page, template_path: str) -> str | None:
    """把模板 JSON 导入当前账号，返回新工作流编号。

    文件通过 Playwright 直接交给网页的上传控件，不会弹出 Windows 文件框。
    CALIBRATE: 导入按钮的位置（可能藏在“新建”下拉里）、导入后是否还要点确认、
    以及新编号从哪里拿（新页地址 / 接口回执 / 列表新增卡片）。
    """
    if not await goto_workspace(page):
        return None
    # 2026-11-30：工作台的活动公告会遮挡导入按钮，先关闭该弹窗。
    notice = page.locator('.noticeModal [role="dialog"]').filter(visible=True)
    notice_close = notice.locator("button.scene-promo-carousel__close").filter(visible=True)
    if await notice_close.count() == 1:
        await notice_close.click(timeout=5000)
        await notice.wait_for(state="hidden", timeout=5000)
    before = set(await list_workflow_ids(page))
    started_ms = int(time.time() * 1000)
    captured: list[str] = []

    async def collect(response):
        if response.request.method != "POST" or "workflow" not in response.url.lower():
            return
        try:
            body = json.dumps(await response.json())
        except Exception:
            return
        captured.extend(re.findall(r'"(?:workflowId|workflow_id|id)"\s*:\s*"?(\d{6,})', body))

    page.on("response", collect)
    try:
        button = page.get_by_role("button", name=IMPORT_BUTTON).filter(visible=True)
        if await button.count() != 1:
            button = page.get_by_text(IMPORT_BUTTON).filter(visible=True)
        if await button.count() == 1:
            async with page.expect_file_chooser(timeout=15000) as chooser:
                await button.click(timeout=8000)
            await (await chooser.value).set_files(template_path)
        else:
            # 没有可见的导入按钮时，只接受明确收 JSON 的隐藏上传框，避免把模板传进头像等无关上传框。
            json_input = page.locator("input[type=file][accept*=json]")
            if await json_input.count() != 1:
                return None
            await json_input.set_input_files(template_path, timeout=10000)
        for name in ("确定", "确认", "导入", "OK"):
            confirm = page.get_by_role("dialog").get_by_role("button", name=name, exact=True).filter(visible=True)
            if await confirm.count() == 1:
                await confirm.click(timeout=5000)
                break
        workflow_id = await _new_workflow_id(page, before, captured, started_ms)
        if workflow_id:
            return workflow_id
        await goto_workspace(page)
        added = {candidate for candidate in await list_workflow_ids(page)
                 if _fresh_workflow_id(candidate, before, started_ms)}
        return added.pop() if len(added) == 1 else None
    finally:
        page.remove_listener("response", collect)


async def open_editor(page, workflow_id: str) -> bool:
    return await _goto(page, editor_url(workflow_id), timeout=PREP_TIMEOUT_MS)


async def ensure_task_panel(page) -> None:
    """让编辑页上的任务列表保持可见，取片脚本靠任务卡读状态、按任务号取消。

    CALIBRATE: 任务列表默认收起时，在这里点开它。
    """
    # 在窄视口中顶栏会隐藏运行控件。
    width = 1920
    await page.set_viewport_size({"width": width, "height": 1080})
    promo_close = page.locator('.ant-modal-wrap[role="dialog"] button.scene-promo-carousel__close').filter(visible=True)
    if await promo_close.count():
        await promo_close.click(timeout=5000)
        await promo_close.wait_for(state="hidden", timeout=5000)
    panel = page.locator(".hide-btn").filter(has_text="任务列表", visible=True)
    count = await panel.count()
    if count != 1:
        raise RuntimeError(f"任务列表按钮定位不唯一：找到 {count} 个")

    async def is_expanded() -> bool:
        aria_expanded = await panel.get_attribute("aria-expanded")
        if aria_expanded is not None:
            return aria_expanded.strip().lower() in {"true", "1"}
        box = await panel.bounding_box()
        return bool(box and box["x"] + box["width"] < width - 2)

    async def wait_expanded() -> bool:
        for _ in range(20):
            if await is_expanded():
                return True
            await page.wait_for_timeout(100)
        return False

    box = await panel.bounding_box()
    if box and box["x"] + box["width"] >= width - 2 and not await is_expanded():
        # 2026-11-29：任务列表点击可能被弹窗拦截；先关弹窗再重试，force 回退后核验确已展开。
        click_errors: list[str] = []
        try:
            await panel.click(timeout=5000)
        except (PlaywrightTimeout, Error) as exc:
            click_errors.append(f"普通点击失败：{type(exc).__name__}: {str(exc).splitlines()[0]}")
            promo_close = page.locator(
                '.ant-modal-wrap[role="dialog"] button.scene-promo-carousel__close'
            ).filter(visible=True)
            if await promo_close.count():
                try:
                    await promo_close.click(timeout=5000)
                    await promo_close.wait_for(state="hidden", timeout=5000)
                except (PlaywrightTimeout, Error) as close_exc:
                    click_errors.append(f"关闭活动弹窗失败：{type(close_exc).__name__}: {str(close_exc).splitlines()[0]}")
            if not await is_expanded():
                try:
                    await panel.click(timeout=5000)
                except (PlaywrightTimeout, Error) as retry_exc:
                    click_errors.append(f"关闭弹窗后普通重试失败：{type(retry_exc).__name__}: {str(retry_exc).splitlines()[0]}")

        if not await wait_expanded():
            try:
                await panel.click(timeout=5000, force=True)
            except (PlaywrightTimeout, Error) as force_exc:
                click_errors.append(f"force=True 点击失败：{type(force_exc).__name__}: {str(force_exc).splitlines()[0]}")
                raise RuntimeError("任务列表展开失败；" + "；".join(click_errors)) from force_exc
            if not await wait_expanded():
                detail = "；".join(click_errors) or "force=True 点击后按钮仍位于收起位置"
                raise RuntimeError(f"任务列表展开失败：force=True 点击后仍未确认面板展开；{detail}")
    await page.locator("button.run-btn").first.wait_for(state="visible", timeout=PREP_TIMEOUT_MS)


# ---------------------------------------------------------------- 福利

async def claim_daily(page) -> tuple[str, str]:
    """点福利中心的领取按钮，以可见的「已领取」核对结果。"""
    title = page.get_by_text("福利中心", exact=True)
    dialog = page.locator(".ant-modal, [role=dialog]").filter(has=title).filter(visible=True).last
    if not await dialog.count():
        welfare = page.get_by_text("福利", exact=True).filter(visible=True)
        try:
            await welfare.click(timeout=8000)
            await dialog.wait_for(timeout=10000)
        except (PlaywrightTimeout, Error):
            return "unknown", "未能从顶栏打开福利中心"

    claim = dialog.get_by_role("button", name="领取积分", exact=True).filter(visible=True)
    claimed = dialog.get_by_text("已领取", exact=True).filter(visible=True)
    try:
        try:
            await claim.or_(claimed).first.wait_for(timeout=10000)
            if await claimed.count() and not await claim.count():
                return "already", "福利中心的每日登录积分显示「已领取」"
            await claim.click(timeout=8000)
            await claimed.wait_for(timeout=10000)
            return "claimed", "点击「领取积分」后，每日登录积分显示「已领取」"
        except (PlaywrightTimeout, Error):
            return "unknown", "福利中心未显示可确认的领取结果"
    finally:
        if await dialog.count():
            close = dialog.locator(".ant-modal-close").or_(
                dialog.get_by_role("button", name=re.compile(r"^(Close|关闭|[×✕✖])$", re.I))
            ).filter(visible=True)
            if await close.count() == 1:
                await close.click(timeout=5000)
            else:
                await page.keyboard.press("Escape")
            await dialog.wait_for(state="hidden", timeout=5000)
