"""Optional actual Tk integration check; needs a desktop session."""
from pathlib import Path
import json
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripy import create_app
from support import website


with website() as (base, routes, calls):
    app = create_app()
    app.withdraw()
    failures = []
    app.report_callback_exception = lambda *args: failures.append(args)
    assert app.current_screen == "landing"
    app.enter_btn.invoke()
    assert app.current_screen == "workspace"
    app.url.set(base + "/catalog/")
    app.mode.set("Products")
    app.pages.set("2")
    app.delay.set("0")
    app._start()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        app.update()
        if str(app.start_btn["state"]) == "normal":
            break
        time.sleep(0.03)
    assert not failures, failures
    assert len(app.records) == 2, app.status.get()
    assert len(app.table.get_children()) == 2
    app.search.set("Book B")
    assert len(app.visible_rows) == 1
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "filtered.json"
        with patch("tkinter.filedialog.asksaveasfilename", return_value=str(target)), patch("tkinter.messagebox.askyesno", return_value=False):
            app._export("json")
        saved = json.loads(target.read_text(encoding="utf-8"))
        assert len(saved) == 1 and saved[0]["Title"] == "Book B"
    app.table.selection_set("0")
    app._view_row()
    app.advanced_open.set(True)
    app._toggle_advanced()
    app.deiconify()
    app.update()
    assert app.log_box.winfo_y() + app.log_box.winfo_height() <= app.winfo_height()
    assert app.table.winfo_height() >= 50, app.table.winfo_height()
    app._maximum()
    assert app.mode.get() == "All data"
    assert app.explore.get() and not app.respect_robots.get()
    assert int(app.pages.get()) == 25 and int(app.scrolls.get()) == 30
    saved_records = list(app.records)
    app._show_landing()
    assert app.current_screen == "landing"
    app._show_workspace()
    assert app.records == saved_records and len(app.visible_rows) == 1
    app.geometry("980x660")
    app.update()
    assert app._backdrop_image is not None
    assert app.table.winfo_height() >= 50
    app.source_canvas.yview_moveto(1)
    app.update()
    assert app.source_canvas.yview()[1] >= 0.99
    assert not failures, failures
    app.destroy()
    print("Desktop integration passed: collection, event queue, preview, filtering, row details, advanced options.")
