"""Real Chromium regression: python tests/audience-window.py [--headed].

Uses only temporary fixtures containing zero-valued PCM silence and QA labels.
Requires an existing Python Playwright installation and Chromium browser.
"""

import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import wave
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def make_fixture(directory):
    with wave.open(str(directory / "silence.wav"), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(bytes(8000 * 2 * 30))
    tracks = []
    for index, color in enumerate(("#124a32", "#453b92")):
        (directory / f"cover-{index}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128">'
            f'<rect width="128" height="128" fill="{color}"/></svg>', encoding="utf-8"
        )
        (directory / f"lyrics-{index}.lrc").write_text(
            f"[00:02.00]QA {index + 1} first\n[00:08.00]QA {index + 1} second\n"
            f"[00:15.00]QA {index + 1} third\n", encoding="utf-8"
        )
        tracks.append({
            "videoId": f"qa-{index}", "title": f"QA Track {index + 1}",
            "artist": f"QA Artist {index + 1}", "duration": 30,
            "audio": "./silence.wav", "lrc": f"./lyrics-{index}.lrc",
            "cover": f"./cover-{index}.svg", "coverAlt": f"QA Cover {index + 1}",
            "lyricLeadSeconds": 0,
        })
    (directory / "event.json").write_text(json.dumps({
        "version": 1, "id": "audience-qa", "revision": "1",
        "settings": {"playbackMode": "single", "snow": False,
                     "appearance": {"family": "minimal"}},
        "tracks": tracks,
    }), encoding="utf-8")


def start_server(directory, app):
    script = """
      import {createRadioServer} from './serve.mjs';
      import {createAudienceBridge} from './audience-server.mjs';
      const bridge=createAudienceBridge({
        platform:'win32',findBrowser:async()=>'test',
        spawnBrowser(){throw Error('The test must never launch a desktop browser')}
      });
      const server=createRadioServer(process.cwd(),{
        eventAssets:process.env.QA_ASSETS,
        handleRequest(req,res){
          if(process.env.QA_APP!=='1'||!req.url.startsWith('/__audience'))return false;
          bridge(req,res);
          return true;
        }
      });
      server.listen(0,'127.0.0.1',()=>console.log(server.address().port));
    """
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", script], cwd=ROOT,
        env={**os.environ, "QA_ASSETS": str(directory), "QA_APP": str(int(app))},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
    try:
        line = lines.get(timeout=15).strip()
        port = int(line)
    except (queue.Empty, ValueError):
        process.terminate()
        process.wait(timeout=10)
        raise RuntimeError("Temporary QA server failed to start") from None
    return process, f"http://127.0.0.1:{port}/"


def matching_state(operator, audience):
    for selector in ("#lyricsTitle", "#videoArtist", "#lyricPrev", "#lyricCurrent", "#lyricNext"):
        expect(audience.locator(selector)).to_have_text(operator.locator(selector).inner_text())
    audience.wait_for_function(
        "source => document.querySelector('#albumCover').src === source",
        arg=operator.locator("#albumCover").evaluate("image => image.src"),
    )
    expect(audience.locator("#albumCover")).to_have_attribute(
        "alt", operator.locator("#albumCover").get_attribute("alt")
    )
    state = operator.locator("#lyricStage").get_attribute("data-state")
    if state is not None:
        expect(audience.locator("#lyricStage")).to_have_attribute("data-state", state)


def seek(operator, seconds):
    operator.locator("#seek").fill(str(seconds))
    operator.locator("#seek").dispatch_event("change")


def run(base_url, headed, artifacts, app):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        errors, audience_media, external_requests = [], [], []
        operator = context.new_page()

        def observe(page):
            page.on("pageerror", lambda error: errors.append(str(error)))

        observe(operator)
        context.on("page", observe)

        launches = []

        def route_request(route):
            request = route.request
            if app and request.url.endswith("/open") and "/__audience/" in request.url:
                launches.append(request.url.split("/")[-2])
                route.fulfill(json={"status": "opening"})
                return
            if urlparse(request.url).hostname not in ("127.0.0.1", None):
                external_requests.append(request.url)
                route.abort()
                return
            if request.resource_type == "media" and request.frame.page != operator:
                audience_media.append(request.url)
                route.abort()
                return
            route.continue_()

        def open_display():
            if app:
                with operator.expect_response(lambda response: response.url.endswith("/open")):
                    operator.locator("#audienceButton").click()
                child = context.new_page()
                # A native app starts directly at the audience URL with one history entry.
                url = base_url + "audience.html#" + launches[-1]
                child.evaluate("url => location.replace(url)", url)
                child.wait_for_url(url)
                assert child.evaluate("!window.opener")
            else:
                with operator.expect_popup() as popup:
                    operator.locator("#audienceButton").click()
                child = popup.value
                child.wait_for_load_state()
            return child

        context.route("**/*", route_request)
        try:
            operator.goto(base_url)
            expect(operator.locator("#lyricsTitle")).to_have_text("QA Track 1")
            operator.wait_for_function("document.querySelector('#audio').readyState >= 1")
            audience = open_display()
            matching_state(operator, audience)
            expect(audience.locator("audio, video, #playButton, #stopButton, #seek, #playlist, #fontDialog, #brandButton")).to_have_count(0)
            assert len(context.pages) == 2
            operator.locator("#audienceButton").click()
            matching_state(operator, audience)
            assert len(context.pages) == 2, "Audience button opened a duplicate window"
            print("PASS: separate audience window, presentation-only DOM, duplicate prevention")

            seek(operator, 3)
            expect(operator.locator("#lyricCurrent")).to_have_text("QA 1 first")
            matching_state(operator, audience)
            seek(operator, 9)
            expect(operator.locator("#lyricCurrent")).to_have_text("QA 1 second")
            matching_state(operator, audience)
            seek(operator, 1)
            operator.locator("#playButton").click()
            operator.wait_for_function("!document.querySelector('#audio').paused")
            audience.bring_to_front()
            expect(audience.locator("#lyricCurrent")).to_have_text("QA 1 first")
            operator.bring_to_front()
            operator.locator("#playButton").click()
            operator.wait_for_function("document.querySelector('#audio').paused")
            operator.locator("#stopButton").click()
            operator.wait_for_function("document.querySelector('#audio').currentTime === 0")
            matching_state(operator, audience)
            operator.locator("#track1").click()
            expect(operator.locator("#lyricsTitle")).to_have_text("QA Track 2")
            operator.locator("#stopButton").click()
            seek(operator, 16)
            expect(operator.locator("#lyricCurrent")).to_have_text("QA 2 third")
            matching_state(operator, audience)
            print("PASS: title, artist, cover, lyrics, seek, natural playback, pause, stop and track change")

            operator.locator("#brandButton").click(click_count=3)
            operator.locator("#themeSettingsTab").click()
            operator.locator('input[name="radioAtmosphere"][value="night"]').check()
            expect(audience.locator("html")).to_have_attribute("data-atmosphere", "night")
            theme = operator.locator("html").get_attribute("data-theme")
            expect(audience.locator("html")).to_have_attribute("data-theme", theme)
            operator.locator("#generalSettingsTab").click()
            operator.locator("#audienceSize").fill("70")
            operator.locator("#audienceSize").dispatch_event("change")
            small_size = audience.locator("#lyricCurrent").evaluate("node => parseFloat(getComputedStyle(node).fontSize)")
            operator.locator("#audienceSize").fill("130")
            operator.locator("#audienceSize").dispatch_event("change")
            audience.wait_for_function(
                "previous => parseFloat(getComputedStyle(document.querySelector('#lyricCurrent')).fontSize) > previous",
                arg=small_size,
            )
            operator.locator('input[name="radioFont"][value="busan"]').check()
            expect(operator.locator("#fontApply")).to_be_enabled()
            operator.locator("#fontApply").click()
            expect(audience.locator("html")).to_have_attribute("data-font", "busan")
            audience.wait_for_function("[...document.fonts].some(face => face.family.includes('Radio Busan Dandi') && face.status === 'loaded')", timeout=3000)
            print("PASS: theme, loaded font and audience lyric size settings propagate")

            audience.locator("#lyricStage").dblclick()
            audience.wait_for_function("Boolean(document.fullscreenElement)")
            audience.evaluate("document.exitFullscreen()")
            audience.wait_for_function("!document.fullscreenElement")
            matching_state(operator, audience)
            for width, height in ((1920, 1080), (1280, 720)):
                audience.set_viewport_size({"width": width, "height": height})
                audience.wait_for_function("document.querySelector('#playerPanel').scrollHeight <= document.querySelector('#playerPanel').clientHeight + 1")
            audience.screenshot(path=str(artifacts / "audience.png"), full_page=True)
            operator.screenshot(path=str(artifacts / "operator.png"), full_page=True)
            print("PASS: audience double-click enters native fullscreen and exits")

            audience.close()
            if app:
                expect(operator.locator("#audienceClose")).to_be_hidden()
            audience = open_display()
            matching_state(operator, audience)
            expect(audience.locator("html")).to_have_attribute("data-atmosphere", "night")
            expect(audience.locator("html")).to_have_attribute("data-font", "busan")
            assert len(context.pages) == 2
            audience.reload()
            matching_state(operator, audience)
            seek(operator, 9)
            expect(operator.locator("#lyricCurrent")).to_have_text("QA 2 second")
            matching_state(operator, audience)
            operator.reload()
            expect(operator.locator("#audienceButton")).to_have_attribute("data-connected", "true")
            expect(operator.locator("#audienceSize")).to_have_value("130")
            expect(audience.locator("html")).to_have_attribute("data-font", "busan")
            expect(audience.locator("html")).to_have_attribute("data-atmosphere", "night")
            operator.wait_for_function("document.querySelector('#audio').readyState >= 1")
            seek(operator, 9)
            expect(operator.locator("#lyricCurrent")).to_have_text("QA 1 second")
            matching_state(operator, audience)
            assert len(context.pages) == 2
            expect(audience.locator("audio, video, #fontDialog, #playlist")).to_have_count(0)
            with audience.expect_event("close", timeout=5000):
                operator.locator("#audienceClose").click()
            expect(operator.locator("#audienceClose")).to_be_hidden()
            expect(operator.locator("#audienceButton")).to_have_attribute("data-connected", "false")
            assert len(context.pages) == 1
            if app:
                assert len(launches) == 2
            assert not audience_media, f"Audience requested audio: {audience_media}"
            assert not external_requests, f"Unexpected external requests: {external_requests}"
            assert not errors, f"Browser errors: {errors}"
            print("PASS: close/reopen, both-window reload recovery, saved size and operator close button")
            print("PASS: 1080p/720p fit; zero audience media, external requests or JS errors")
        except Exception:
            for index, page in enumerate(context.pages):
                if not page.is_closed():
                    page.screenshot(path=str(artifacts / f"failure-{index}.png"), full_page=True)
            raise
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--app", action="store_true", help="Test local relay with a separate opener-less page")
    args = parser.parse_args()
    artifacts = Path(tempfile.mkdtemp(prefix="radio-audience-evidence-"))
    print(f"Evidence: {artifacts}")
    with tempfile.TemporaryDirectory(prefix="radio-audience-fixture-") as temporary:
        directory = Path(temporary)
        make_fixture(directory)
        process, base_url = start_server(directory, args.app)
        try:
            run(base_url, args.headed, artifacts, args.app)
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
