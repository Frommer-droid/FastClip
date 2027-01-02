from __future__ import annotations

import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from app.models.clip_item import ClipItem
from app.ui.popup_window import PopupWindow, ROLE_NOTE, ROLE_PINNED


class PopupRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.popup = PopupWindow()
        self.addCleanup(self.popup.deleteLater)
        self.addCleanup(self.popup.hide)

    def test_tabs_rebuild_once_only_when_changed(self):
        bar = self.popup._tab_bar
        tabs = [{"name": str(i)} for i in range(10)]
        signals = []
        self.popup.tab_changed.connect(signals.append)
        with patch.object(bar, "_rebuild_tabs", wraps=bar._rebuild_tabs) as rebuild:
            self.popup.set_tabs(tabs, "3")
            self.assertEqual(1, rebuild.call_count)
            self.popup.set_tabs(tabs, "3")
            self.assertEqual(1, rebuild.call_count)
            tabs[3]["capture_locked"] = True
            self.popup.set_tabs(tabs, "3")
            self.assertEqual(2, rebuild.call_count)
            self.assertTrue(bar.tabData(3)["capture_locked"])
        self.popup.set_tabs(tabs, "2", "5")
        self.assertEqual(2, bar.currentIndex())
        self.assertEqual("5", bar.preferredOverflowTabName())
        self.popup.set_tabs([], "")
        self.assertEqual(-1, bar.currentIndex())
        self.assertEqual([], signals)

    def test_reuse_rows_and_reset_selection_and_index(self):
        popup = self.popup
        items = [ClipItem(key=str(i), text=str(i)) for i in range(30)]
        popup.set_items(items)
        first = popup._list.item(0)
        popup._list.select_row(20)
        popup._list._pending_index_input = "2"
        popup.set_items(items)
        self.assertIs(first, popup._list.item(0))
        popup.show_popup(False)
        self.app.processEvents()
        self.assertEqual("", popup._list._pending_index_input)
        self.assertEqual(0, popup._list.currentRow())
        self.assertEqual([first], popup._list.selectedItems())
        self.assertEqual(0, popup._list.verticalScrollBar().value())
        items[0].note = "note"
        items[0].pinned = True
        popup.set_items(items)
        self.assertTrue(popup._list.item(0).data(ROLE_PINNED))
        self.assertEqual("note", popup._list.item(0).data(ROLE_NOTE))

    def test_long_text_keeps_full_search_data_and_reopens_unfiltered(self):
        popup = self.popup
        text = "начало " * 10000 + "окончание"
        items = [ClipItem(key="a", text="short"), ClipItem(key="b", text=text)]
        popup.set_items(items)
        self.assertLess(len(popup._list.item(1).text()), 5000)
        popup._search_input.setText("окончание")
        self.assertEqual(1, popup._list.count())
        self.assertEqual(text, popup._filtered_items()[0].text)
        popup.set_items(items)
        popup.show_popup(False)
        self.app.processEvents()
        self.assertEqual(2, popup._list.count())
        self.assertEqual("", popup._search_input.text())
        self.assertEqual(0, popup._list.currentRow())
        self.assertGreater(
            popup._list.visualItemRect(popup._list.item(1)).height(),
            popup._list.visualItemRect(popup._list.item(0)).height(),
        )

    def test_resize_reflows_reused_rows(self):
        popup = self.popup
        items = [ClipItem(key="a", text="Слово " * 22)]
        popup.resize(440, 420)
        popup.set_items(items)
        popup.show_popup(False)
        self.app.processEvents()
        row = popup._list.item(0)
        narrow = popup._list.visualItemRect(row)
        popup.resize(960, 420)
        self.app.processEvents()
        wide = popup._list.visualItemRect(row)
        self.assertGreater(wide.width(), narrow.width())
        self.assertLess(wide.height(), narrow.height())
