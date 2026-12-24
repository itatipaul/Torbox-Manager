import unittest

from torbox_manager.runtime import configure_gtk_input_method


class GtkInputMethodTests(unittest.TestCase):
    def test_defaults_to_simple_input_method_when_unset(self):
        env = {}
        configure_gtk_input_method(env)
        self.assertEqual(env["GTK_IM_MODULE"], "gtk-im-context-simple")

    def test_replaces_ibus_selection(self):
        for selection in ("ibus", "IBUS", "ibus:wayland"):
            env = {"GTK_IM_MODULE": selection}
            configure_gtk_input_method(env)
            self.assertEqual(env["GTK_IM_MODULE"], "gtk-im-context-simple")

    def test_preserves_other_explicit_input_method(self):
        env = {"GTK_IM_MODULE": "fcitx"}
        configure_gtk_input_method(env)
        self.assertEqual(env["GTK_IM_MODULE"], "fcitx")

    def test_opt_out_preserves_system_default(self):
        env = {"TORBOX_MANAGER_USE_SYSTEM_IM": "1", "GTK_IM_MODULE": "ibus"}
        configure_gtk_input_method(env)
        self.assertEqual(env["GTK_IM_MODULE"], "ibus")

    def test_opt_out_leaves_unset_module_unset(self):
        env = {"TORBOX_MANAGER_USE_SYSTEM_IM": "1"}
        configure_gtk_input_method(env)
        self.assertNotIn("GTK_IM_MODULE", env)


if __name__ == "__main__":
    unittest.main()
