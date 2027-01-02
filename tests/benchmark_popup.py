"""Time synthetic popup refresh + show + Qt event processing without clipboard access."""

import os
import sys
from statistics import median
from time import perf_counter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from app.config.constants import DEFAULT_CLIP_TAB_NAME, DEFAULT_IMAGE_TAB_NAME
from app.models.clip_item import ClipItem
from app.ui.popup_window import PopupWindow


def measure(n_tabs, n_items, long_text=False, changed=False):
    popup = PopupWindow()
    popup.winId()
    names = [DEFAULT_CLIP_TAB_NAME, DEFAULT_IMAGE_TAB_NAME] + [
        f"Group {i}" for i in range(n_tabs - 2)
    ]
    tabs = [
        dict(name=name, is_buffer=i == 0, is_images=i == 1, is_system=i < 2)
        for i, name in enumerate(names)
    ]
    items = [
        ClipItem(key=str(i), text=f"{i} " + "Sample text for sizing. " * 7)
        for i in range(n_items)
    ]
    if long_text:
        items[0].text = "Example paragraph. " * 3600
    times = []
    for i in range(12):
        if changed:
            items[-1].text = f"New text {i}"
        start = perf_counter()
        popup.set_tabs(tabs, names[0])
        t1 = perf_counter()
        popup.set_items(items)
        t2 = perf_counter()
        popup.show_popup(False)
        app.processEvents()
        app.processEvents()
        end = perf_counter()
        assert popup._list.count() == n_items and popup._list.currentRow() == 0
        times.append(
            [
                (t1 - start) * 1000,
                (t2 - t1) * 1000,
                (end - t2) * 1000,
                (end - start) * 1000,
            ]
        )
        popup.hide()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if "--stable" not in sys.argv:
        print(
            "first=%.1f tabs=%.1f list=%.1f show=%.1f total=%.1f max=%.1f"
            % (
                times[0][-1],
                *(median(col) for col in zip(*times[1:])),
                max(t[-1] for t in times[1:]),
            )
        )
    print(
        "tabs=%d rows=%d long=%s changed=%s OK" % (n_tabs, n_items, long_text, changed),
        flush=True,
    )
    popup.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    app = QApplication([])
    for args in [(4, 19), (4, 19, True), (4, 500), (4, 500, False, True), (14, 19)]:
        measure(*args)
