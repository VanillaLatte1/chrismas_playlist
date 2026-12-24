"""Chromium integration checks using only the audience test's silent WAV fixture."""
import json
from pathlib import Path
import runpy
import tempfile
from playwright.sync_api import expect, sync_playwright

helpers = runpy.run_path(str(Path(__file__).with_name("audience-window.py")))


def exercise(browser, url, path):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
      window.Audio = class extends Audio {
        constructor(...args) { super(...args); window.testMusic = this }
      };
    """)
    page.goto(url)
    button = page.locator("#meditationButton")
    toggle = page.locator("#remoteToggle")
    expect(button).to_be_hidden()
    toggle.click()
    expect(button).to_be_enabled()
    with page.expect_file_chooser() as chooser:
        button.click()
    chooser.value.set_files(path / "silence.wav")
    expect(button).to_have_text("묵상음악 전환")
    page.locator("#brandButton").click(click_count=3)
    expect(page.locator("#meditationFileName")).to_have_text("silence.wav")
    page.locator("#fontDialogClose").click()
    page.locator("#meditationVolume").fill("32")
    page.reload()
    toggle.click()
    expect(button).to_have_text("묵상음악 전환")
    expect(page.locator("#meditationVolume")).to_have_value("32")
    with page.expect_popup() as popup:
        page.locator("#audienceButton").click()
    screen = popup.value
    panel = screen.locator("#playerPanel")
    expect(panel).to_be_visible()
    expect(screen.locator("#remotePanel, #remoteToggle")).to_have_count(0)
    page.bring_to_front()
    page.locator("#playButton").click()
    for width in (1440, 1024, 390, 320):
        page.set_viewport_size({"width": width, "height": 800})
        box = page.locator("#remotePanel").bounding_box()
        controls = page.locator(".transport").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width
        assert box["x"] >= controls["x"] + controls["width"] or box["y"] + box["height"] <= controls["y"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1440, "height": 900})
    button.click()
    page.wait_for_function("audio.volume < .8 && audio.volume > .2 && testMusic.volume > .05")
    page.locator("#remoteFold").click()
    expect(button).to_be_hidden()
    page.locator("#remoteFold").click()
    page.locator("#remoteClose").click()
    expect(button).to_be_hidden()
    assert page.evaluate("!testMusic.paused")
    toggle.click()
    expect(panel).to_have_attribute("data-meditation", "true")
    expect(screen.locator("#lyricStage")).to_have_css("opacity", "0")
    page.wait_for_function("audio.paused && audio.currentTime === 0 && audio.volume === 1")
    assert page.evaluate("testMusic.loop && !testMusic.paused && Math.abs(testMusic.volume - .32) < .001")
    expect(page.locator("#lyricsTitle")).to_have_text("QA Track 1")
    page.evaluate("testMusic.currentTime = testMusic.duration - .25")
    page.wait_for_function("testMusic.currentTime < 2 && !testMusic.paused")
    button.click()
    page.wait_for_function("testMusic.volume < .28 && !testMusic.paused")
    page.wait_for_function("testMusic.paused && testMusic.volume === 0")
    expect(panel).to_have_attribute("data-meditation", "true")
    print("PASS file selection, persistence, layout, manual fade, audience, loop and fade-out")

    page.locator("#brandButton").click(click_count=3)
    page.locator("#playbackModeAll").check()
    page.locator("#fontDialogClose").click()
    page.locator("#playButton").click()
    expect(panel).to_have_attribute("data-meditation", "false")
    helpers["seek"](page, 24)
    assert page.evaluate("testMusic.paused")
    page.wait_for_function("!testMusic.paused")
    assert page.evaluate("audio.currentTime >= 25 && audio.currentTime < 26")
    page.wait_for_function("audio.paused && audio.currentTime === 0 && !testMusic.paused")
    expect(page.locator("#lyricsTitle")).to_have_text("QA Track 1")
    page.locator("#nextTrack").click()
    expect(button).to_be_enabled()
    expect(panel).to_have_attribute("data-meditation", "false")
    assert page.evaluate("testMusic.paused && audio.volume === 1")
    helpers["seek"](page, 29)
    page.wait_for_function("audio.ended")
    assert page.evaluate("testMusic.paused")
    print("PASS automatic fade in all mode, manual next and unaffected track")

    page.locator("#track1").click()
    helpers["seek"](page, 28)
    button.click()
    page.wait_for_function("audio.ended && !testMusic.paused")
    expect(button).to_have_text("묵상음악 종료")
    page.locator("#meditationAuto").uncheck()
    page.locator("#track0").click()
    helpers["seek"](page, 29)
    expect(page.locator("#lyricsTitle")).to_have_text("QA Track 2")
    assert page.evaluate("testMusic.paused")
    print("PASS manual transition on a non-target and disabled automation")

    page.locator("#track0").click()
    button.click()
    page.wait_for_function("audio.volume < .9")
    page.locator("#track1").click()
    page.wait_for_function("audio.currentTime > .4")
    assert page.evaluate("!audio.paused && audio.volume === 1 && testMusic.paused")
    page.locator("#track0").click()
    page.evaluate("() => {testMusic.play = () => Promise.reject(new Error('test rejection'))}")
    button.click()
    expect(page.locator("#meditationMessage")).to_be_visible()
    assert page.evaluate("!audio.paused && audio.volume === 1 && testMusic.paused")
    expect(panel).to_have_attribute("data-meditation", "false")
    page.reload()
    toggle.click()
    expect(page.locator("#meditationAuto")).not_to_be_checked()
    grip = page.locator("#remoteGrip").bounding_box()
    page.mouse.move(grip["x"] + 16, grip["y"] + 10)
    page.mouse.down()
    page.mouse.move(680, 500, steps=5)
    page.mouse.up()
    assert 620 < page.locator("#remotePanel").bounding_box()["x"] < 680
    page.set_viewport_size({"width": 320, "height": 480})
    page.wait_for_function("remotePanel.getBoundingClientRect().right <= innerWidth && remotePanel.getBoundingClientRect().bottom <= innerHeight")
    assert not errors, errors
    print("PASS interrupted fade and media failure recovery")


def bundled(browser, url):
    page = browser.new_page()
    page.add_init_script("""
      window.Audio = class extends Audio {
        constructor(...args) { super(...args); window.testMusic = this }
      };
    """)
    page.goto(url)
    page.locator("#remoteToggle").click()
    button = page.locator("#meditationButton")
    expect(button).to_have_text("묵상음악 전환")
    expect(page.locator("#meditationSettings")).to_be_hidden()
    assert page.evaluate("testMusic.src.endsWith('/reflection.wav') && audio.paused")
    button.click()
    page.wait_for_function("!testMusic.paused && testMusic.volume > 0")
    assert page.evaluate("audio.paused")
    page.locator("#track1").click()
    page.wait_for_function("!audio.paused && testMusic.paused && audio.volume === 1")
    print("PASS event audio without registration, idle start and manual song selection")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="meditation-test-") as temp, sync_playwright() as p:
        folder = Path(temp)
        helpers["make_fixture"](folder)
        manifest = folder / "event.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["settings"]["meditationTrackIds"] = ["qa-0"]
        manifest.write_text(json.dumps(data), encoding="utf-8")
        browser = p.chromium.launch()
        for default in (False, True):
            if default:
                (folder / "reflection.wav").write_bytes((folder / "silence.wav").read_bytes())
                data["settings"]["meditationAudio"] = "./reflection.wav"
                manifest.write_text(json.dumps(data), encoding="utf-8")
            process, base = helpers["start_server"](folder, False)
            try:
                if default:
                    bundled(browser, base)
                else:
                    exercise(browser, base, folder)
            finally:
                process.terminate()
                process.wait(timeout=10)
        browser.close()
