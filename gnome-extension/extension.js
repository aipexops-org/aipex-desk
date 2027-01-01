// GNOME on Wayland does not let kitty raise itself, so the hub asks the shell to do it (server.py: raise_kitty).
import Gio from 'gi://Gio';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const IFACE = `<node><interface name="local.HubFocus"><method name="Raise">
<arg type="s" direction="in" name="title"/><arg type="b" direction="out" name="found"/>
</method></interface></node>`;

export default class HubFocus extends Extension {
    enable() {
        this._bus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._bus.export(Gio.DBus.session, '/local/HubFocus');
    }

    disable() {
        this._bus.unexport();
        this._bus = null;
    }

    // Only kitty windows: the one with this title, else the first.
    Raise(title) {
        const kitty = global.get_window_actors().map(a => a.meta_window).filter(w => w.get_wm_class() === 'kitty');
        const win = kitty.find(w => w.get_title() === title) ?? kitty[0];
        if (win) Main.activateWindow(win);
        return !!win;
    }
}
