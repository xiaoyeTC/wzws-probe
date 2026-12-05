"""WZWS 第 1 层探针（在 GitHub Actions runner 上跑）。

只做一件事：从 runner 的出口 IP + 它的 Chrome，打开 52pojie 的任务页，
看能不能通过「JS 指纹挑战」这一层。

不需要 cookie、不需要任何 secret：
  - 第 1 层挑战发生在登录之前，跟 cookie 无关
  - 所以这个仓库即使公开也不会泄露任何账号信息

判定标准（已在本机验证）：
  - 通过  → 页面出现 <img id="Image1" src="/waf_text_captcha"> 或跳到 waf_text_verify.html
  - 失败  → 一直停在含 wzwsquestion 的挑战页，/waf_zw_verify 反复返回 404
"""
import os
import sys
import time

BASE = "https://www.52pojie.cn"
TARGET = "/home.php?mod=task&do=apply&id=2"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
STEALTH_JS = "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"

MAX_NAV = int(os.environ.get("MAX_NAV", "4"))
POLL = int(os.environ.get("POLL", "5"))       # 每次导航后轮询几轮
POLL_GAP = float(os.environ.get("POLL_GAP", "2.0"))

net = []
t0 = time.time()


def log(msg):
    print(f"[{time.time() - t0:6.1f}s] {msg}", flush=True)


def main():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir="/tmp/probe-profile",
            headless=False,                     # xvfb 提供虚拟显示 → 非无头真 Chrome
            channel="chrome",
            args=["--disable-blink-features=AutomationControlled",
                  "--exclude-switches=enable-automation",
                  "--no-default-browser-check",
                  "--no-sandbox"],
            user_agent=UA, locale="zh-CN", timezone_id="Asia/Shanghai",
            viewport={"width": 1440, "height": 900},
            ignore_default_args=["--enable-automation"],
        )
        ctx.add_init_script(STEALTH_JS)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def on_resp(r):
            if "/waf_" in r.url:
                net.append((round(time.time() - t0, 1), r.status,
                            r.url.replace(BASE, "")[:70]))

        page.on("response", on_resp)

        try:
            gpu = page.evaluate(
                "() => { const c = document.createElement('canvas');"
                " const gl = c.getContext('webgl');"
                " if (!gl) return 'no-webgl';"
                " const d = gl.getExtension('WEBGL_debug_renderer_info');"
                " return d ? gl.getParameter(d.UNMASKED_RENDERER_WEBGL) : 'no-debug-info'; }"
            )
        except Exception as e:
            gpu = f"probe-failed: {type(e).__name__}"
        log(f"WebGL renderer: {gpu}")
        print(f"::notice::WebGL={gpu}", flush=True)

        verdict = "STUCK"
        for nav in range(1, MAX_NAV + 1):
            try:
                page.goto(BASE + TARGET, wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                log(f"导航 #{nav} 异常: {type(e).__name__}: {str(e)[:120]}")
            hit = "unknown"
            for _ in range(POLL):
                time.sleep(POLL_GAP)
                try:
                    url = page.url
                    html = page.content()
                except Exception:
                    continue
                if "waf_text_captcha" in html or "waf_text_verify" in url:
                    hit = "captcha"
                    break
                if "wzwsquestion" in html:
                    hit = "wzws"
                    continue
                hit = "other"
                break
            log(f"导航 #{nav}: {hit}  url={page.url[:80]}")
            if hit == "captcha":
                verdict = "PASS"
                break

        log("waf 响应链:")
        for item in net:
            log(f"    {item}")

        print()
        print("=" * 50)
        if verdict == "PASS":
            print("RESULT: PASS — 第 1 层 JS 挑战已通过，落到文字验证码页")
            print("        说明 runner 的浏览器指纹被 WZWS 接受，云端方案可行。")
        else:
            print("RESULT: STUCK — 一直停在 JS 挑战页，第 1 层没过")
            print("        说明 runner 的浏览器指纹/出口 IP 被 WZWS 拒绝。")
        print("=" * 50, flush=True)

        # 把结论写成文件，由 workflow 回填到仓库，方便外部直接读取
        lines = [
            f"verdict: {verdict}",
            f"webgl_renderer: {gpu}",
            f"elapsed_sec: {time.time() - t0:.1f}",
            f"runner: {os.environ.get('RUNNER_OS', '?')} / {os.environ.get('ImageOS', '?')}",
            f"run_id: {os.environ.get('GITHUB_RUN_ID', '?')}",
            "",
            "waf_response_chain:",
        ]
        for item in net:
            lines.append(f"  {item}")
        with open("result.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        log("result.txt 已写入")
        try:
            ctx.close()
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
