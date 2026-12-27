from tests.qt import WindowCase


class FlowChecks(WindowCase):
    def test_vendor_accessible_name_resets_when_selection_changes(self):
        page = self.window.switches
        first, second = self.window.space.add("one two")
        page.refresh()
        page.table.select(first)
        page._set_vendor._choose("Cisco IOS")
        page.table.select(second)
        self.assertEqual(page._set_vendor.accessibleName(), "Set vendor: Vendor")
