"""GTK4 + libadwaita interface."""
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import __version__, core  # noqa: E402

APP_ID = "io.github.protonlauncher.ProtonLauncher"

CSS = b"""
.game-icon { border-radius: 10px; }
.log-view { font-family: monospace; font-size: 10pt; padding: 8px; }
.running-label { color: @success_color; font-weight: bold; }
"""


def ui(fn, *a):
    """Run fn on the GTK main thread."""
    GLib.idle_add(lambda: (fn(*a), False)[1])


def open_path(path):
    Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(str(path)).get_uri(), None)


def tilde(path):
    p, home = str(path), str(Path.home())
    return GLib.markup_escape_text("~" + p[len(home):] if p.startswith(home) else p)


def arch_label(path):
    arch = core.proton_arch(path)
    if arch == core.host_arch():
        return "Native"
    return "x86-64 via box64" if core.host_arch() == "aarch64" else arch


# ======================================================================= main window
class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Proton Launcher", default_width=760, default_height=620)
        self.protons = core.find_protons()
        self.games = core.load_games()
        for g in self.games:              # migrate older config files
            g.setdefault("id", uuid.uuid4().hex)
        self.procs = {}                   # game id -> Popen
        self.logs = {}                    # game id -> Gtk.TextBuffer

        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        self.toasts.set_child(view)
        self.set_content(self.toasts)

        header = Adw.HeaderBar()
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add a program")
        add.connect("clicked", lambda *_: self.add_game())
        header.pack_start(add)
        menu = Gio.Menu()
        menu.append("Manage Proton", "win.protons")
        menu.append("Open Data Folder", "win.data")
        menu.append("About Proton Launcher", "win.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True))
        view.add_top_bar(header)

        self.banner = Adw.Banner(title="No Proton installed yet", button_label="Download GE-Proton")
        self.banner.connect("button-clicked", lambda *_: ProtonDialog(self, autostart=True).present(self))
        view.add_top_bar(self.banner)

        for name, cb in (("protons", lambda *_: ProtonDialog(self).present(self)),
                         ("data", lambda *_: open_path(core.DATA)),
                         ("about", lambda *_: self.about())):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)

        # empty state
        empty_btn = Gtk.Button(label="Add a Program", halign=Gtk.Align.CENTER)
        empty_btn.add_css_class("pill")
        empty_btn.add_css_class("suggested-action")
        empty_btn.connect("clicked", lambda *_: self.add_game())
        empty = Adw.StatusPage(icon_name="applications-games-symbolic", title="Your Library Is Empty",
                               description="Add a Windows program (.exe or .msi) to run it with Proton",
                               child=empty_btn)

        # library list
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=24, margin_bottom=24, margin_start=12, margin_end=12)
        title = Gtk.Label(label="Library", xalign=0)
        title.add_css_class("title-2")
        box.append(title)
        box.append(self.list)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(Adw.Clamp(maximum_size=720, child=box))

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(empty, "empty")
        self.stack.add_named(scroller, "library")
        view.set_content(self.stack)

        # drag & drop .exe files onto the window
        drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop.connect("drop", lambda _t, f, *_: (self.add_game_from(f.get_path()), True)[1])
        self.add_controller(drop)

        self.refresh()

    # ------------------------------------------------------------- data
    def refresh(self, protons=True):
        if protons:
            self.protons = core.find_protons()
        self.banner.set_revealed(not self.protons)
        while (row := self.list.get_row_at_index(0)) is not None:
            self.list.remove(row)
        for g in self.games:
            self.list.append(self.make_row(g))
        self.stack.set_visible_child_name("library" if self.games else "empty")

    def save(self):
        core.save_games(self.games)

    def proton_for(self, g):
        if g.get("proton") in self.protons:
            return g["proton"]
        return core.default_proton(self.protons)

    def toast(self, text, timeout=3):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=timeout))

    # ------------------------------------------------------------- rows
    def make_row(self, g):
        running = self.is_running(g)
        proton = self.proton_for(g)
        sub = "Running" if running else (proton or "No Proton installed")
        row = Adw.ActionRow(title=GLib.markup_escape_text(g["name"]),
                            subtitle=GLib.markup_escape_text(sub), activatable=True)
        if running:
            row.add_css_class("running")
        icon = g.get("icon")
        img = Gtk.Image.new_from_file(icon) if icon and Path(icon).is_file() else \
            Gtk.Image.new_from_icon_name("application-x-executable")
        img.set_pixel_size(40)
        img.add_css_class("game-icon")
        row.add_prefix(img)

        if running:
            row.add_suffix(Adw.Spinner() if hasattr(Adw, "Spinner") else Gtk.Spinner(spinning=True))
        gear = Gtk.Button(icon_name="emblem-system-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text="Settings")
        gear.add_css_class("flat")
        gear.connect("clicked", lambda *_: GameDialog(self, g).present(self))
        row.add_suffix(gear)

        play = Gtk.Button(valign=Gtk.Align.CENTER)
        play.set_child(Adw.ButtonContent(
            icon_name="media-playback-stop-symbolic" if running else "media-playback-start-symbolic",
            label="Stop" if running else "Play"))
        play.add_css_class("destructive-action" if running else "suggested-action")
        play.connect("clicked", lambda *_: self.stop(g) if self.is_running(g) else self.play(g))
        row.add_suffix(play)
        row.connect("activated", lambda *_: GameDialog(self, g).present(self))
        return row

    # ------------------------------------------------------------- actions
    def add_game(self):
        dlg = Gtk.FileDialog(title="Choose a Windows Program")
        f = Gtk.FileFilter(name="Windows programs")
        for pat in ("*.exe", "*.EXE", "*.msi", "*.MSI", "*.bat"):
            f.add_pattern(pat)
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        dlg.set_filters(store)
        dlg.set_default_filter(f)

        def done(d, res):
            try:
                path = d.open_finish(res).get_path()
            except GLib.Error:
                return
            self.add_game_from(path)
        dlg.open(self, None, done)

    def add_game_from(self, path):
        if not path:
            return
        g = dict(id=uuid.uuid4().hex, name=Path(path).stem, exe=path, args="",
                 prefix=str(core.default_prefix(path)), proton=core.default_proton(self.protons),
                 env="", wined3d=False, log=False)
        self.games.append(g)
        self.save()
        self.refresh(protons=False)

        def icon():
            p = core.exe_icon(path)
            if p:
                g["icon"] = str(p)
                ui(lambda: (self.save(), self.refresh(protons=False)))
        threading.Thread(target=icon, daemon=True).start()
        GameDialog(self, g, new=True).present(self)

    def is_running(self, g):
        p = self.procs.get(g["id"])
        return p is not None and p.poll() is None

    def log_buffer(self, g):
        return self.logs.setdefault(g["id"], Gtk.TextBuffer())

    def play(self, g, exe=None, label=None):
        proton = self.proton_for(g)
        if not proton:
            ProtonDialog(self, autostart=True).present(self)
            return
        target = exe or g["exe"]
        if exe is None and not Path(target).is_file():
            self.toast(f"Can't find {target}")
            return
        buf = self.log_buffer(g)
        try:
            p = core.launch(self.protons[proton], target, g["prefix"], "" if exe else g.get("args", ""),
                            g.get("wined3d"), g.get("log"), g.get("env", ""))
        except Exception as e:
            self.toast(f"Couldn't start: {e}")
            return
        buf.insert(buf.get_end_iter(), f"── {label or g['name']} · {proton} ──\n")
        if exe is None:
            self.procs[g["id"]] = p
            first = not (Path(g["prefix"]) / "pfx").is_dir()
            self.toast("Setting up a new prefix — the first launch takes a while" if first
                       else f"Starting {g['name']}…")
            self.refresh(protons=False)

        def pump():
            for line in p.stdout:
                ui(buf.insert, buf.get_end_iter(), line)
            rc = p.wait()
            ui(finished, rc)

        def finished(rc):
            buf.insert(buf.get_end_iter(), f"── exited with code {rc} ──\n\n")
            if exe is None:
                self.refresh(protons=False)
                if rc not in (0, -15):
                    t = Adw.Toast(title=f"{GLib.markup_escape_text(g['name'])} exited with an error",
                                  button_label="Show Log", timeout=6)
                    t.connect("button-clicked", lambda *_: LogDialog(g["name"], buf).present(self))
                    self.toasts.add_toast(t)
        threading.Thread(target=pump, daemon=True).start()

    def stop(self, g):
        proton = self.proton_for(g)
        if proton:
            threading.Thread(target=core.kill_prefix,
                             args=(self.protons[proton], g["prefix"], self.procs.get(g["id"])),
                             daemon=True).start()
        self.toast(f"Stopping {g['name']}…")

    def remove(self, g):
        self.games = [x for x in self.games if x["id"] != g["id"]]
        self.save()
        self.refresh(protons=False)

    def about(self):
        Adw.AboutDialog(application_name="Proton Launcher", version=__version__,
                        application_icon=APP_ID, developer_name="Proton Launcher contributors",
                        comments="Run Windows programs with Proton — no Steam required.",
                        license_type=Gtk.License.MIT_X11).present(self)


# ======================================================================= game settings
class GameDialog(Adw.Dialog):
    def __init__(self, win, g, new=False):
        super().__init__(title=g["name"], content_width=560, content_height=680)
        self.win, self.g = win, g
        view = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        if new:
            play = Gtk.Button(label="Play")
            play.add_css_class("suggested-action")
            play.connect("clicked", lambda *_: (self.commit(), self.close(), win.play(g)))
            hb.pack_end(play)
        view.add_top_bar(hb)
        page = Adw.PreferencesPage()
        view.set_content(page)
        self.set_child(view)

        # general
        gen = Adw.PreferencesGroup(title="General")
        self.name = Adw.EntryRow(title="Name", text=g["name"])
        self.exe_row = Adw.ActionRow(title="Program", subtitle=tilde(g["exe"]),
                                     subtitle_lines=2)
        browse = Gtk.Button(icon_name="document-open-symbolic", valign=Gtk.Align.CENTER,
                            tooltip_text="Choose another file")
        browse.add_css_class("flat")
        browse.connect("clicked", self.pick_exe)
        self.exe_row.add_suffix(browse)
        self.args = Adw.EntryRow(title="Launch Arguments", text=g.get("args", ""))
        for w in (self.name, self.exe_row, self.args):
            gen.add(w)
        page.add(gen)

        # compatibility
        comp = Adw.PreferencesGroup(title="Compatibility")
        names = list(win.protons)
        self.proton = Adw.ComboRow(title="Proton Version",
                                   model=Gtk.StringList.new(names or ["None installed"]))
        cur = win.proton_for(g)
        if cur in names:
            self.proton.set_selected(names.index(cur))
        if cur:
            self.proton.set_subtitle(arch_label(win.protons[cur]))
        self.proton.connect("notify::selected", self.on_proton)
        self.wined3d = Adw.SwitchRow(title="Use OpenGL Instead of Vulkan",
                                     subtitle="Try this if the game shows a black screen or crashes",
                                     active=g.get("wined3d", False))
        self.log = Adw.SwitchRow(title="Save Proton Log", subtitle=f"Written to {tilde(core.LOGS)}",
                                 active=g.get("log", False))
        self.env = Adw.EntryRow(title="Environment Variables (e.g. DXVK_HUD=fps)", text=g.get("env", ""))
        for w in (self.proton, self.wined3d, self.log, self.env):
            comp.add(w)
        page.add(comp)

        # prefix tools
        pre = Adw.PreferencesGroup(title="Prefix", description=tilde(g["prefix"]))
        for title, sub, icon, cb in (
            ("Open C: Drive", "Browse this program's Windows files", "folder-open-symbolic", self.open_c),
            ("Wine Settings", "Run winecfg in this prefix", "preferences-system-symbolic",
             lambda *_: (self.commit(), win.play(g, exe="winecfg", label="winecfg"))),
            ("Output Log", "See what Proton printed", "utilities-terminal-symbolic",
             lambda *_: LogDialog(g["name"], win.log_buffer(g)).present(self)),
        ):
            r = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
            r.add_prefix(Gtk.Image.new_from_icon_name(icon))
            r.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            r.connect("activated", cb)
            pre.add(r)
        page.add(pre)

        danger = Adw.PreferencesGroup()
        rm = Adw.ButtonRow(title="Remove from Library") if hasattr(Adw, "ButtonRow") else None
        if rm:
            rm.add_css_class("destructive-action")
            rm.connect("activated", self.confirm_remove)
        else:
            rm = Gtk.Button(label="Remove from Library", halign=Gtk.Align.CENTER)
            rm.add_css_class("destructive-action")
            rm.add_css_class("pill")
            rm.connect("clicked", self.confirm_remove)
        danger.add(rm)
        page.add(danger)

        self.connect("closed", lambda *_: self.commit())

    def on_proton(self, *_):
        names = list(self.win.protons)
        i = self.proton.get_selected()
        if 0 <= i < len(names):
            self.proton.set_subtitle(arch_label(self.win.protons[names[i]]))

    def pick_exe(self, *_):
        dlg = Gtk.FileDialog(title="Choose a Windows Program")

        def done(d, res):
            try:
                self.g["exe"] = d.open_finish(res).get_path()
            except GLib.Error:
                return
            self.exe_row.set_subtitle(tilde(self.g["exe"]))
        dlg.open(self.win, None, done)

    def open_c(self, *_):
        c = Path(self.g["prefix"]) / "pfx/drive_c"
        if c.is_dir():
            open_path(c)
        else:
            self.win.toast("Run the program once to create its C: drive")

    def commit(self):
        if self.g not in self.win.games:
            return
        g = self.g
        g["name"] = self.name.get_text().strip() or Path(g["exe"]).stem
        g["args"] = self.args.get_text()
        g["env"] = self.env.get_text()
        g["wined3d"] = self.wined3d.get_active()
        g["log"] = self.log.get_active()
        names = list(self.win.protons)
        i = self.proton.get_selected()
        if 0 <= i < len(names):
            g["proton"] = names[i]
        self.win.save()
        self.win.refresh(protons=False)

    def confirm_remove(self, *_):
        a = Adw.AlertDialog(heading=f"Remove {self.g['name']}?",
                            body="It's removed from the library. Its prefix folder and saves are kept.")
        a.add_response("cancel", "Cancel")
        a.add_response("remove", "Remove")
        a.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)

        def resp(_d, r):
            if r == "remove":
                self.win.remove(self.g)
                self.close()
        a.connect("response", resp)
        a.present(self)


# ======================================================================= log viewer
class LogDialog(Adw.Dialog):
    def __init__(self, name, buf):
        super().__init__(title=f"{name} — Output", content_width=760, content_height=480)
        view = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        clear = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text="Clear")
        clear.connect("clicked", lambda *_: buf.set_text(""))
        hb.pack_start(clear)
        view.add_top_bar(hb)
        tv = Gtk.TextView(buffer=buf, editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        tv.add_css_class("log-view")
        sw = Gtk.ScrolledWindow(vexpand=True, child=tv)
        view.set_content(sw)
        self.set_child(view)
        GLib.idle_add(lambda: tv.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0) and False)


# ======================================================================= Proton manager
class ProtonDialog(Adw.Dialog):
    def __init__(self, win, autostart=False):
        super().__init__(title="Proton Versions", content_width=560, content_height=560)
        self.win = win
        self.cancel = False
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.page = Adw.PreferencesPage()
        view.set_content(self.page)
        self.set_child(view)

        get = Adw.PreferencesGroup(title="Download",
                                   description="GE-Proton is a community build of Proton that works without Steam.")
        self.dl_row = Adw.ActionRow(title="Latest GE-Proton",
                                    subtitle=f"Build for this machine ({core.host_arch()})")
        self.dl_btn = Gtk.Button(label="Download", valign=Gtk.Align.CENTER)
        self.dl_btn.add_css_class("suggested-action")
        self.dl_btn.connect("clicked", self.download)
        self.dl_row.add_suffix(self.dl_btn)
        get.add(self.dl_row)
        self.bar = Gtk.ProgressBar(visible=False, margin_top=8)
        get.add(self.bar)
        self.page.add(get)

        self.installed = None
        self.fill()
        if autostart:
            GLib.idle_add(lambda: self.download() and False)

    def fill(self):
        if self.installed:
            self.page.remove(self.installed)
        self.installed = Adw.PreferencesGroup(title="Installed")
        protons = core.find_protons()
        default = core.default_proton(protons)
        if not protons:
            self.installed.add(Adw.ActionRow(title="Nothing installed yet"))
        for name, path in protons.items():
            ours = path.parent == core.PROTONS
            sub = f"{arch_label(path)} · {'Downloaded' if ours else 'From Steam'}"
            if name == default:
                sub += " · Default"
            r = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle=sub)
            if ours:
                b = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Delete")
                b.add_css_class("flat")
                b.connect("clicked", self.confirm_delete, name)
                r.add_suffix(b)
            self.installed.add(r)
        self.page.add(self.installed)

    def confirm_delete(self, _b, name):
        a = Adw.AlertDialog(heading=f"Delete {name}?",
                            body="Programs set to use it will switch to another installed version.")
        a.add_response("cancel", "Cancel")
        a.add_response("delete", "Delete")
        a.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        a.connect("response", lambda _d, r: r == "delete" and (core.remove_proton(name), self.fill(),
                                                                  self.win.refresh()))
        a.present(self)

    def download(self, *_):
        self.dl_btn.set_sensitive(False)
        self.bar.set_visible(True)

        def progress(frac, msg):
            ui(lambda: (self.bar.set_fraction(frac), self.dl_row.set_subtitle(msg)))

        def work():
            try:
                name = core.install_ge_proton(progress=progress, cancelled=lambda: self.cancel)
                ui(done, name, None)
            except Exception as e:
                ui(done, None, e)

        def done(name, err):
            self.dl_btn.set_sensitive(True)
            self.bar.set_visible(False)
            if err:
                self.dl_row.set_subtitle(f"Failed: {err}")
            else:
                self.dl_row.set_subtitle(f"{name} is installed")
                self.win.toast(f"{name} ready")
            self.fill()
            self.win.refresh()
        threading.Thread(target=work, daemon=True).start()


# ======================================================================= entry
class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def window(self):
        return self.get_active_window() or Window(self)

    def do_activate(self):
        self.window().present()

    def do_open(self, files, _n, _hint):     # "Open with Proton Launcher" from a file manager
        w = self.window()
        w.present()
        for f in files:
            w.add_game_from(f.get_path())


def run(files=()):
    return App().run(sys.argv[:1] + [str(Path(f).resolve()) for f in files])
