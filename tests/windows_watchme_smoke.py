"""On a real Windows: "watch me" sees real clicks and typing in a real form (never the password box), then does the job again."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["PC_CONTROL"] = "1"
from jarvis import confirm, config, watchme, winfocus  # noqa: E402

FORM = r'''
param([string]$Out)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$f = New-Object Windows.Forms.Form -Property @{ Text = "Zorp Form"; StartPosition = "Manual"; Location = "200,200"; Size = "420,260"; TopMost = $true }
function Label($text, $top) { $f.Controls.Add((New-Object Windows.Forms.Label -Property @{ Text = $text; Location = "20,$top"; Size = "80,24" })) }
Label "Name" 20
$name = New-Object Windows.Forms.TextBox -Property @{ Location = "110,20"; Width = 220 }
$f.Controls.Add($name)
Label "Password" 70
$secret = New-Object Windows.Forms.TextBox -Property @{ Location = "110,70"; Width = 220; UseSystemPasswordChar = $true }
$f.Controls.Add($secret)
$go = New-Object Windows.Forms.Button -Property @{ Text = "Go"; Location = "110,130"; Size = "100,30" }
$go.Add_Click({ Set-Content -Path $Out -Value $name.Text })
$f.Controls.Add($go)
$f.Add_Shown({ $f.Activate(); $name.Focus(); $p = $go.PointToScreen((New-Object Drawing.Point(50, 15))); Set-Content -Path "$Out.at" -Value "$($p.X) $($p.Y)" })
[void]$f.ShowDialog()
'''


def open_form(folder: Path, name: str):
    script, out = folder / "form.ps1", folder / f"{name}.txt"
    script.write_text(FORM, encoding="utf-8")
    process = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Out", str(out)])
    end = time.monotonic() + 60
    while not Path(f"{out}.at").exists() and time.monotonic() < end:
        time.sleep(0.5)
    time.sleep(1)
    winfocus.focus(lambda t: t == "Zorp Form")
    x, y = map(int, Path(f"{out}.at").read_text().split())
    return process, out, (x, y)


def main():
    from pynput import keyboard, mouse
    folder = Path(tempfile.mkdtemp())
    keys, pointer = keyboard.Controller(), mouse.Controller()
    process, out, at = open_form(folder, "shown")
    recorder = watchme.Recorder(watchme.Recording("fill the form"), config.DATA_DIR / "skills" / "smoke")
    try:
        recorder.start()
        time.sleep(3)
        for text in ("thato", None, "hunter2"):
            if text is None:
                keys.tap(keyboard.Key.tab)
                time.sleep(0.5)
                continue
            for char in text:
                keys.tap(char)
                time.sleep(0.15)
        pointer.position = at
        time.sleep(0.3)
        pointer.click(mouse.Button.left)
        time.sleep(2)
        recorder.stop()
    finally:
        process.kill()
    steps = recorder.rec.result()
    print("steps:", steps, "| pictures:", recorder.shots, "| broke:", recorder.rec.why)
    assert "hunter" not in str(steps), "THE PASSWORD WAS RECORDED"
    assert "type Name: thato" in steps and "you: type the password" in steps and "click Go" in steps, steps

    watchme.save({"fill the form": {"steps": steps}})
    confirm.set_confirmer(lambda question: print("asked:", question) or True)
    process, out, _at = open_form(folder, "replayed")
    try:
        for job in (lambda: watchme.run("fill the form"), watchme.carry_on):
            confirm.begin_turn("run fill the form")
            print("said:", job().say)
            winfocus.focus(lambda t: t == "Zorp Form")
        time.sleep(2)
        assert out.exists() and out.read_text().strip().lower() == "thato", "the replay did not fill the name and press Go"
        print("watch me: OK")
    finally:
        process.kill()


if __name__ == "__main__":
    main()
