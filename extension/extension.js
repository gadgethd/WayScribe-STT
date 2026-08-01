import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const APP_BUS_NAME = 'io.github.gadgethd.WayScribeSTT';
const APP_OBJECT_PATH = '/io/github/gadgethd/WayScribeSTT';
const KEYBINDING = 'keybinding';
const APP_IFACE = '<node><interface name="io.github.gadgethd.WayScribeSTT">' +
    '<method name="Toggle"/>' +
    '<method name="Start"/>' +
    '<method name="Stop"/>' +
    '<method name="Quit"/>' +
    '<method name="ShowSettings"/>' +
    '<method name="GetModelLoadingMode">' +
    '  <arg type="s" name="mode" direction="out"/>' +
    '</method>' +
    '<method name="SetModelLoadingMode">' +
    '  <arg type="s" name="mode" direction="in"/>' +
    '</method>' +
    '<signal name="Update">' +
    '  <arg type="s" name="state"/>' +
    '  <arg type="s" name="text"/>' +
    '</signal>' +
    '<signal name="ModelLoadingModeChanged">' +
    '  <arg type="s" name="mode"/>' +
    '</signal>' +
    '</interface></node>';

const INDICATOR_WIDTH = 540;
const INDICATOR_HEIGHT = 96;
const INDICATOR_MARGIN = 28;
const STATE_META = {
    loading: {
        title: 'Loading speech model',
        detail: 'Preparing Whisper locally…',
        icon: 'view-refresh-symbolic',
        shortcut: 'Press again  ·  Cancel',
    },
    listening: {
        title: 'Listening',
        detail: 'Speak naturally — silence finishes automatically',
        icon: 'audio-input-microphone-symbolic',
        shortcut: null,
    },
    speaking: {
        title: 'Hearing you',
        detail: 'Keep going…',
        icon: 'audio-input-microphone-symbolic',
        shortcut: null,
    },
    transcribing: {
        title: 'Transcribing',
        detail: 'Turning your speech into text…',
        icon: 'document-edit-symbolic',
        shortcut: 'Just a moment',
    },
    typing: {
        title: 'Pasting',
        detail: 'Inserting the complete transcript…',
        icon: 'input-keyboard-symbolic',
        shortcut: 'Done',
    },
    error: {
        title: 'Couldn’t complete dictation',
        detail: 'Open settings to check the microphone and model',
        icon: 'dialog-warning-symbolic',
        shortcut: 'Right-click  ·  Settings',
    },
};

export default class WayScribeSttExtension extends Extension {
    enable() {
        // Initialize every resource before doing work so a normal JavaScript
        // exception can always be cleaned up without affecting other extensions.
        this._settings = null;
        this._settingsChangedId = null;
        this._keybindingRegistered = false;
        this._watchId = null;
        this._proxy = null;
        this._updateSignalId = null;
        this._indicator = null;
        this._menu = null;
        this._menuManager = null;
        this._monitorsChangedId = null;
        this._scrollLaterId = null;
        this._shortcutText = '';
        this._modelLoadingItem = null;
        this._settingModelLoadingItem = false;

        try {
            this._settings = this.getSettings();

            // Mutter treats a missing key as a fatal GLib error. Validate it
            // before calling addKeybinding(), so a packaging mistake can only
            // disable this extension instead of aborting GNOME Shell.
            if (!this._settings.settings_schema.has_key(KEYBINDING))
                throw new Error(`Settings schema is missing '${KEYBINDING}'`);

            this._bind();
            this._settingsChangedId = this._settings.connect(
                `changed::${KEYBINDING}`,
                () => {
                    this._unbind();
                    this._bind();
                    this._updateShortcutText();
                });
            this._updateShortcutText();

            this._buildIndicator();

            this._dbusNode = Gio.DBusNodeInfo.new_for_xml(APP_IFACE);
            this._watchId = Gio.bus_watch_name(
                Gio.BusType.SESSION,
                APP_BUS_NAME,
                Gio.BusNameWatcherFlags.NONE,
                () => this._updateProxy(true),
                () => this._updateProxy(false));
        } catch (error) {
            this._cleanup();
            throw error;
        }
    }

    disable() {
        this._cleanup();
    }

    _cleanup() {
        this._unbind();
        if (this._settings && this._settingsChangedId !== null) {
            this._settings.disconnect(this._settingsChangedId);
            this._settingsChangedId = null;
        }
        this._settings = null;
        if (this._watchId !== null) {
            Gio.bus_unwatch_name(this._watchId);
            this._watchId = null;
        }
        this._updateProxy(false);
        this._destroyIndicator();
        this._dbusNode = null;
    }

    // ---- D-Bus ---------------------------------------------------------------

    _updateProxy(nameVisible) {
        if (this._proxy) {
            if (this._updateSignalId !== null) {
                this._proxy.disconnect(this._updateSignalId);
                this._updateSignalId = null;
            }
            this._proxy = null;
        }
        if (!nameVisible) {
            if (this._indicator)
                this._hideIndicator();
            return;
        }
        try {
            this._proxy = new Gio.DBusProxy({
                g_bus_type: Gio.BusType.SESSION,
                g_name: APP_BUS_NAME,
                g_interface_name: 'io.github.gadgethd.WayScribeSTT',
                g_object_path: APP_OBJECT_PATH,
                g_interface_info: this._dbusNode.lookup_interface(
                    'io.github.gadgethd.WayScribeSTT'),
            });
            this._proxy.init(null);
            this._updateSignalId = this._proxy.connect('g-signal',
                (_proxy, _sender, signalName, parameters) => {
                    if (signalName === 'Update')
                        this._onUpdate(parameters);
                    else if (signalName === 'ModelLoadingModeChanged')
                        this._setModelLoadingMode(parameters.deepUnpack()[0]);
                });
            this._refreshModelLoadingMode();
        } catch (e) {
            logError(e, 'wayscribe-stt: failed to connect to the app');
            this._proxy = null;
        }
    }

    _call(method, parameters = null) {
        if (this._proxy) {
            this._proxy.call(method, parameters, Gio.DBusCallFlags.NONE, 2000, null,
                (proxy, result) => {
                    try {
                        proxy.call_finish(result);
                    } catch (e) {
                        logError(e, `wayscribe-stt: D-Bus ${method} call failed`);
                    }
                });
        }
    }

    _refreshModelLoadingMode() {
        if (!this._proxy)
            return;
        this._proxy.call('GetModelLoadingMode', null, Gio.DBusCallFlags.NONE, 2000, null,
            (proxy, result) => {
                try {
                    const [mode] = proxy.call_finish(result).deepUnpack();
                    this._setModelLoadingMode(mode);
                } catch (e) {
                    logError(e, 'wayscribe-stt: could not read model loading mode');
                }
            });
    }

    _setModelLoadingMode(mode) {
        if (!this._modelLoadingItem)
            return;
        this._settingModelLoadingItem = true;
        this._modelLoadingItem.setToggleState(mode === 'on_demand');
        this._settingModelLoadingItem = false;
    }

    // ---- hotkey --------------------------------------------------------------

    _bind() {
        if (!this._settings || this._keybindingRegistered)
            return;
        const accels = this._settings.get_strv(KEYBINDING);
        if (accels.length === 0 || !accels[0])
            return;
        Main.wm.addKeybinding(KEYBINDING, this._settings,
            Meta.KeyBindingFlags.NONE,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW,
            () => this._toggle());
        this._keybindingRegistered = true;
    }

    _unbind() {
        if (!this._keybindingRegistered)
            return;
        Main.wm.removeKeybinding(KEYBINDING);
        this._keybindingRegistered = false;
    }

    _updateShortcutText() {
        const accel = this._settings?.get_strv(KEYBINDING)?.[0] ?? '';
        const modifiers = [];
        let key = accel;
        for (const [token, label] of [
            ['<Control>', 'Ctrl'],
            ['<Primary>', 'Ctrl'],
            ['<Shift>', 'Shift'],
            ['<Alt>', 'Alt'],
            ['<Super>', 'Super'],
        ]) {
            if (key.toLowerCase().includes(token.toLowerCase())) {
                modifiers.push(label);
                key = key.replace(new RegExp(token, 'i'), '');
            }
        }
        if (key)
            modifiers.push(key.toLowerCase() === 'space' ? 'Space' : key);
        this._shortcutText = modifiers.join(' + ');
    }

    _toggle() {
        if (this._proxy)
            this._call('Toggle');
        else
            Main.notify('WayScribe-STT', 'The WayScribe-STT companion app is not running.');
    }

    // ---- indicator -----------------------------------------------------------

    _buildIndicator() {
        this._shown = false;
        this._visualizerPhase = 0;
        this._indicator = new St.Widget({
            style_class: 'stt-indicator',
            reactive: true,
            visible: false,
            x: 0,
            y: 0,
            width: INDICATOR_WIDTH,
            height: INDICATOR_HEIGHT,
        });

        this._card = new St.BoxLayout({
            style_class: 'stt-card',
            width: INDICATOR_WIDTH,
            height: INDICATOR_HEIGHT,
        });

        this._iconShell = new St.Bin({
            style_class: 'stt-icon-shell',
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._icon = new St.Icon({
            icon_name: 'audio-input-microphone-symbolic',
            style_class: 'stt-icon',
        });
        this._iconShell.set_child(this._icon);

        this._content = new St.BoxLayout({
            vertical: true,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'stt-content',
        });
        this._header = new St.BoxLayout({style_class: 'stt-header'});
        this._stateLabel = new St.Label({
            text: 'Listening',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'stt-title',
        });
        this._shortcutLabel = new St.Label({
            text: 'Ctrl + Space  ·  Finish',
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'stt-shortcut',
        });
        this._header.add_child(this._stateLabel);
        this._header.add_child(this._shortcutLabel);

        this._partialLabel = new St.Label({
            text: STATE_META.listening.detail,
            style_class: 'stt-transcript',
            x_align: Clutter.ActorAlign.START,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._partialLabel.clutter_text.single_line_mode = true;
        this._partialLabel.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        // A clipped actor is deliberately used instead of St.ScrollView: the
        // latter rejects labels that do not implement StScrollable on Shell 50.
        this._transcriptViewport = new St.Widget({
            style_class: 'stt-transcript-viewport',
            x_expand: true,
            clip_to_allocation: true,
            layout_manager: new Clutter.BinLayout(),
        });
        this._transcriptViewport.add_child(this._partialLabel);

        this._content.add_child(this._header);
        this._content.add_child(this._transcriptViewport);

        this._wave = new St.BoxLayout({
            style_class: 'stt-wave',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._waveBars = [];
        for (const height of [10, 18, 28, 18, 10]) {
            const bar = new St.Widget({
                style_class: 'stt-wave-bar',
                width: 4,
                height,
                y_align: Clutter.ActorAlign.CENTER,
            });
            this._wave.add_child(bar);
            this._waveBars.push(bar);
        }

        this._card.add_child(this._iconShell);
        this._card.add_child(this._content);
        this._card.add_child(this._wave);
        this._indicator.add_child(this._card);
        Main.uiGroup.add_child(this._indicator);

        this._indicator.connect('button-press-event',
            (_actor, event) => this._onButton(event));

        this._menu = new PopupMenu.PopupMenu(this._indicator, 0, St.Side.TOP);
        this._menu.actor.hide();
        this._menuManager = new PopupMenu.PopupMenuManager(this._indicator);
        this._menuManager.addMenu(this._menu);
        const settingsItem = new PopupMenu.PopupMenuItem('Open settings\u2026');
        settingsItem.connect('activate', () => this._call('ShowSettings'));
        this._modelLoadingItem = new PopupMenu.PopupSwitchMenuItem(
            'Load model only when needed', false);
        this._modelLoadingItem.connect('toggled', (_item, enabled) => {
            if (this._settingModelLoadingItem)
                return;
            const mode = enabled ? 'on_demand' : 'startup';
            this._call(
                'SetModelLoadingMode',
                new GLib.Variant('(s)', [mode]));
        });
        const quitItem = new PopupMenu.PopupMenuItem('Quit WayScribe-STT');
        quitItem.connect('activate', () => this._call('Quit'));
        this._menu.addMenuItem(this._modelLoadingItem);
        this._menu.addMenuItem(settingsItem);
        this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._menu.addMenuItem(quitItem);
        Main.uiGroup.add_child(this._menu.actor);

        this._monitorsChangedId = Main.layoutManager.connect('monitors-changed',
            () => this._position());
    }

    _destroyIndicator() {
        if (this._scrollLaterId !== null) {
            global.compositor.get_laters().remove(this._scrollLaterId);
            this._scrollLaterId = null;
        }
        if (this._monitorsChangedId !== null) {
            Main.layoutManager.disconnect(this._monitorsChangedId);
            this._monitorsChangedId = null;
        }
        if (this._menu) {
            this._menu.destroy();
            this._menu = null;
        }
        this._menuManager = null;
        this._modelLoadingItem = null;
        this._settingModelLoadingItem = false;
        if (this._indicator) {
            this._indicator.remove_all_transitions();
            this._indicator.destroy();
        }
        this._indicator = null;
        this._card = null;
        this._iconShell = null;
        this._icon = null;
        this._content = null;
        this._header = null;
        this._stateLabel = null;
        this._shortcutLabel = null;
        this._partialLabel = null;
        this._transcriptViewport = null;
        this._wave = null;
        this._waveBars = null;
        this._shown = false;
    }

    _onButton(event) {
        if (event.get_button() === Clutter.BUTTON_PRIMARY) {
            this._call('Toggle');
            return Clutter.EVENT_STOP;
        }
        if (event.get_button() === Clutter.BUTTON_SECONDARY) {
            this._menu.toggle();
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }

    _onUpdate(parameters) {
        if (this._indicator === null)
            return;
        const [state, text] = parameters.deepUnpack();
        if (state === 'off') {
            this._hideIndicator();
            return;
        }

        const meta = STATE_META[state] ?? STATE_META.error;
        const safeState = STATE_META[state] ? state : 'error';
        this._indicator.set_style_class_name(
            `stt-indicator stt-state-${safeState}`);
        this._stateLabel.text = meta.title;
        this._shortcutLabel.text = meta.shortcut ??
            (this._shortcutText ? `${this._shortcutText}  ·  Finish` : 'Click  ·  Finish');
        this._icon.icon_name = meta.icon;
        this._partialLabel.text = (text || '').trim() || meta.detail;
        this._followTranscript();
        this._updateVisualizer(safeState);
        this._showIndicator();
    }

    _followTranscript() {
        if (!this._transcriptViewport)
            return;
        const laters = global.compositor.get_laters();
        if (this._scrollLaterId !== null)
            laters.remove(this._scrollLaterId);
        this._scrollLaterId = laters.add(Meta.LaterType.BEFORE_REDRAW, () => {
            this._scrollLaterId = null;
            if (!this._transcriptViewport || !this._partialLabel)
                return false;
            const [, naturalWidth] = this._partialLabel.get_preferred_width(-1);
            this._partialLabel.width = naturalWidth;
            const target = -Math.max(
                0, naturalWidth - this._transcriptViewport.width);
            if (Math.abs(this._partialLabel.translation_x - target) > 0.5) {
                this._partialLabel.ease({
                    translation_x: target,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    duration: 140,
                });
            }
            return false;
        });
    }

    _showIndicator() {
        this._position();
        if (this._shown)
            return;
        this._shown = true;
        this._indicator.remove_all_transitions();
        this._indicator.visible = true;
        this._indicator.opacity = 0;
        this._indicator.translation_y = 12;
        this._indicator.ease({
            opacity: 255,
            translation_y: 0,
            duration: 180,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    _hideIndicator() {
        if (!this._shown) {
            this._indicator.visible = false;
            return;
        }
        this._shown = false;
        this._indicator.remove_all_transitions();
        this._indicator.ease({
            opacity: 0,
            translation_y: 8,
            duration: 140,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
                if (!this._shown)
                    this._indicator.visible = false;
            },
        });
    }

    _updateVisualizer(state) {
        const active = state === 'listening' || state === 'speaking';
        this._wave.visible = active;
        if (!active)
            return;

        const patterns = state === 'speaking'
            ? [
                [12, 26, 38, 22, 14],
                [28, 16, 34, 40, 18],
                [18, 36, 20, 28, 38],
            ]
            : [
                [8, 12, 18, 12, 8],
                [10, 16, 12, 16, 10],
            ];
        const heights = patterns[this._visualizerPhase++ % patterns.length];
        this._waveBars.forEach((bar, index) => {
            bar.remove_all_transitions();
            bar.ease({
                height: heights[index],
                opacity: state === 'speaking' ? 255 : 170,
                duration: 220,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            });
        });
    }

    _position() {
        if (this._indicator === null)
            return;
        const monitorIndex = Main.layoutManager.primaryIndex;
        const workArea = Main.layoutManager.getWorkAreaForMonitor(monitorIndex);
        if (!workArea)
            return;
        this._indicator.set_position(
            workArea.x + Math.round((workArea.width - INDICATOR_WIDTH) / 2),
            workArea.y + workArea.height - INDICATOR_HEIGHT - INDICATOR_MARGIN);
    }
}
