"""Вікно налаштувань (GTK 4 + libadwaita)."""

import contextlib
import threading
from pathlib import Path

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, GObject, Gtk

from . import audio, battery, effects, hid
from .presets import BANDS, GAIN_MAX, GAIN_MIN, GAIN_STEP, PRESETS, band_label, clamp_gain
from .settings import DRC_MODES, Settings

APP_ID = "local.Arctis9"
UDEV_RULE = Path(__file__).resolve().parent.parent / "udev" / "70-arctis9.rules"
UDEV_INSTALL = (
    'install -m 644 "$1" /etc/udev/rules.d/70-arctis9.rules && udevadm control --reload'
    " && udevadm trigger --subsystem-match=hidraw && udevadm settle"
)

REFRESH_SECONDS = 3
# Драйвер ядра опитує приймач кожні 3 с; таймер запитуємо перед самим
# опитуванням, щоб драйвер якнайменше вважав навушники вимкненими (див. hid.py).
AUTO_OFF_QUERY_DELAY_MS = 2700
AUTO_OFF_QUERY_ATTEMPTS = 3
SERVICE_POLL_MS = 300
LIVE_UPDATE_MS = 80
SAVE_DELAY_MS = 500

UNSAVED = "Власні налаштування"
DRC_LABELS = ("Вимкнено", "Низький", "Середній", "Високий")
DRC_SUBTITLE = "Вирівнює гучність тихих і гучних звуків"
EFFECTS_SUBTITLE = "Еквалайзер, об'ємний звук і компресор"
EFFECTS_BUSY = "Перезапуск служби ефектів…"
SIDETONE_LEVELS = ("off", "low", "medium", "high")
SIDETONE_LABELS = ("Вимкнено", "Низьке", "Середнє", "Високе")
AUTO_OFF_CHOICES = (0, 5, 10, 15, 30, 45, 60)
SURROUND_SUBTITLE = "Віртуальний 7.1 за імпульсними відгуками DTS Headphone:X"
SURROUND_DOWNLOADING = "Завантаження імпульсних відгуків…"


def auto_off_label(minutes):
    return f"{minutes} хв" if minutes else "Ніколи"


def band_caption(gain):
    return f"{gain:+.1f}" if gain else "0"


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Arctis 9", default_width=560, default_height=860)
        self.settings = Settings()
        self.graph = audio.snapshot()
        self.receiver = None
        self._receiver_watch = 0
        self._auto_off_timer = 0
        self._auto_off_attempts = 0
        self._auto_off_choices = list(AUTO_OFF_CHOICES)
        self._battery = None
        self._offline_unconfirmed = False
        self._effects_node = self.graph.nodes.get(effects.SINK_NAME)
        self._effects_wait = 0
        self._effects_tries = 0
        self._effects_busy = False
        self._live_timer = 0
        self._save_timer = 0
        self._mic_timer = 0
        self._preset_names = []
        self._syncing = 0  # віджети змінює програма, а не користувач

        page = Adw.PreferencesPage()
        for group in (
            self._build_battery_group(),
            self._build_sound_group(),
            self._build_equalizer_group(),
            self._build_microphone_group(),
            self._build_power_group(),
        ):
            page.add(group)

        self._toasts = Adw.ToastOverlay(child=page)
        self._banner = Adw.Banner(
            title="Немає доступу до приймача: самопрослуховування й автовимкнення недоступні",
            button_label="Надати доступ",
        )
        self._banner.connect("button-clicked", self._on_grant_access)
        view = Adw.ToolbarView(content=self._toasts)
        view.add_top_bar(Adw.HeaderBar())
        view.add_top_bar(self._banner)
        self.set_content(view)

        self._sync_effects()
        self._sync_equalizer()
        self._sync_microphone()
        self._tick()
        tick = GLib.timeout_add_seconds(REFRESH_SECONDS, self._tick)
        self.connect("notify::is-active", self._on_active_changed)
        self.connect("close-request", self._on_close, tick)
        GLib.idle_add(self._reconcile_effects)

    @contextlib.contextmanager
    def _synced(self):
        """Позначає програмну зміну віджетів: обробники її ігнорують."""
        self._syncing += 1
        try:
            yield
        finally:
            self._syncing -= 1

    @contextlib.contextmanager
    def _muted(self, widgets_handlers):
        with self._synced():
            for widget, handler_id in widgets_handlers:
                GObject.signal_handler_block(widget, handler_id)
            try:
                yield
            finally:
                for widget, handler_id in widgets_handlers:
                    if GObject.signal_handler_is_connected(widget, handler_id):
                        GObject.signal_handler_unblock(widget, handler_id)

    # --- Побудова інтерфейсу ---

    def _build_battery_group(self):
        self._battery_icon = Gtk.Image(pixel_size=64)
        self._battery_percent = Gtk.Label(css_classes=["title-1"])
        self._battery_level = Gtk.LevelBar(margin_start=48, margin_end=48)
        self._battery_status = Gtk.Label(css_classes=["dim-label"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for widget in (self._battery_icon, self._battery_percent, self._battery_level, self._battery_status):
            box.append(widget)
        group = Adw.PreferencesGroup()
        group.add(box)
        return group

    def _build_sound_group(self):
        self._effects_row = Adw.SwitchRow(title="Обробка звуку", subtitle=EFFECTS_SUBTITLE)
        self._effects_handler = self._effects_row.connect("notify::active", self._on_effects_toggled)
        self._surround_row = Adw.SwitchRow(title="Об'ємний звук", subtitle=SURROUND_SUBTITLE)
        self._surround_handler = self._surround_row.connect("notify::active", self._on_surround_toggled)
        self._drc_row = Adw.ComboRow(
            title="Динамічний діапазон",
            subtitle=DRC_SUBTITLE,
            model=Gtk.StringList.new(DRC_LABELS),
        )
        self._drc_handler = self._drc_row.connect("notify::selected", self._on_drc_selected)
        group = Adw.PreferencesGroup(title="Звук")
        for row in (self._effects_row, self._surround_row, self._drc_row):
            group.add(row)
        return group

    def _build_equalizer_group(self):
        save = Gtk.Button(
            icon_name="document-save-as-symbolic",
            tooltip_text="Зберегти як профіль",
            css_classes=["flat"],
            valign=Gtk.Align.CENTER,
        )
        save.connect("clicked", self._on_save_profile)
        self._delete_button = Gtk.Button(
            icon_name="user-trash-symbolic",
            tooltip_text="Видалити профіль",
            css_classes=["flat"],
            valign=Gtk.Align.CENTER,
        )
        self._delete_button.connect("clicked", self._on_delete_profile)
        buttons = Gtk.Box(spacing=6)
        buttons.append(save)
        buttons.append(self._delete_button)

        self._preset_row = Adw.ComboRow(title="Пресет")
        self._preset_handler = self._preset_row.connect("notify::selected", self._on_preset_selected)

        self._band_scales, self._band_values, self._band_handlers = [], [], []
        sliders = Gtk.Box(homogeneous=True, css_classes=["card"], margin_top=12)
        for index, freq in enumerate(BANDS):
            caption = Gtk.Label(css_classes=["caption", "numeric"], margin_top=12)
            scale = Gtk.Scale(
                orientation=Gtk.Orientation.VERTICAL,
                inverted=True,
                adjustment=Gtk.Adjustment(lower=GAIN_MIN, upper=GAIN_MAX, step_increment=GAIN_STEP, page_increment=3),
                height_request=190,
                tooltip_text=f"{freq} Гц",
            )
            self._band_handlers.append(scale.connect("value-changed", self._on_band_changed, index))
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            column.append(caption)
            column.append(scale)
            column.append(Gtk.Label(label=band_label(freq), css_classes=["caption", "dim-label"], margin_bottom=12))
            sliders.append(column)
            self._band_scales.append(scale)
            self._band_values.append(caption)

        self._equalizer_group = Adw.PreferencesGroup(
            title="Еквалайзер", description="Підсилення смуг у децибелах", header_suffix=buttons
        )
        self._equalizer_group.add(self._preset_row)
        self._equalizer_group.add(sliders)
        return self._equalizer_group

    def _build_microphone_group(self):
        self._mic_scale = Gtk.Scale(
            adjustment=Gtk.Adjustment(lower=0, upper=100, step_increment=1, page_increment=10),
            draw_value=True,
            value_pos=Gtk.PositionType.LEFT,
            width_request=260,
            valign=Gtk.Align.CENTER,
        )
        self._mic_scale.set_format_value_func(lambda _scale, value: f"{value:.0f} %")
        self._mic_scale.connect("value-changed", self._on_mic_changed)
        self._mic_row = Adw.ActionRow(title="Гучність мікрофона")
        self._mic_row.add_suffix(self._mic_scale)

        self._sidetone_row = Adw.ComboRow(
            title="Самопрослуховування",
            subtitle="Чути власний голос у навушниках",
            model=Gtk.StringList.new(SIDETONE_LABELS),
        )
        self._sidetone_handler = self._sidetone_row.connect("notify::selected", self._on_sidetone_selected)
        group = Adw.PreferencesGroup(title="Мікрофон")
        group.add(self._mic_row)
        group.add(self._sidetone_row)
        return group

    def _build_power_group(self):
        self._auto_off_row = Adw.ComboRow(
            title="Автовимкнення",
            subtitle="Вимикає навушники після бездіяльності",
            model=Gtk.StringList.new([auto_off_label(m) for m in self._auto_off_choices]),
        )
        self._auto_off_handler = self._auto_off_row.connect("notify::selected", self._on_auto_off_selected)
        group = Adw.PreferencesGroup(title="Живлення")
        group.add(self._auto_off_row)
        return group

    def _toast(self, text):
        self._toasts.add_toast(Adw.Toast(title=text))

    # --- Періодичне оновлення ---

    def _tick(self):
        self._refresh_battery()
        if self.receiver is None:
            self._open_receiver()
        return GLib.SOURCE_CONTINUE

    def _refresh_battery(self):
        state = battery.read_battery()
        went_offline = state is not None and not state.online and self._battery is not None and self._battery.online
        if went_offline and not self._offline_unconfirmed:
            # Драйвер на мить показує «вимкнені», коли приймач відповідає на
            # запит таймера; віримо лише двом зчитуванням поспіль.
            self._offline_unconfirmed = True
            return
        self._offline_unconfirmed = False
        self._battery = state
        online = state is not None and state.online
        self._battery_icon.set_from_icon_name(battery.icon_name(state))
        self._battery_percent.set_label(f"{state.percent} %" if online else "—")
        self._battery_level.set_value(state.percent / 100 if online else 0)
        self._battery_status.set_label(battery.describe(state))

    def _on_active_changed(self, *_args):
        if self.is_active():
            self.graph = audio.snapshot()
            self._sync_microphone()

    def _on_close(self, _window, tick):
        GLib.source_remove(tick)
        for timer in (self._auto_off_timer, self._effects_wait, self._mic_timer):
            if timer:
                GLib.source_remove(timer)
        if self._live_timer:
            GLib.source_remove(self._live_timer)
            self._apply_gains()
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_gains()
        self._close_receiver()
        return False

    # --- Приймач: самопрослуховування й автовимкнення ---

    def _open_receiver(self):
        path = hid.find_hidraw()
        denied = False
        if path is not None:
            try:
                self.receiver = hid.Receiver.open(path)
            except PermissionError:
                denied = True
            except OSError:
                pass
        self._banner.set_revealed(denied)
        if self.receiver is not None:
            self._auto_off_attempts = 0
            self._receiver_watch = GLib.unix_fd_add_full(
                GLib.PRIORITY_DEFAULT,
                self.receiver.fd,
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_receiver_io,
            )
        self._sync_hardware()

    def _close_receiver(self):
        if self._receiver_watch:
            GLib.source_remove(self._receiver_watch)
            self._receiver_watch = 0
        if self._auto_off_timer:
            GLib.source_remove(self._auto_off_timer)
            self._auto_off_timer = 0
        if self.receiver is not None:
            self.receiver.close()
            self.receiver = None

    def _on_receiver_io(self, _fd, _condition):
        try:
            got_status = self.receiver.read()
        except OSError:
            self._receiver_watch = 0
            self._close_receiver()
            self._sync_hardware()
            return GLib.SOURCE_REMOVE
        want_auto_off = (
            got_status
            and self.receiver.online
            and self.receiver.auto_off is None
            and not self._auto_off_timer
            and self._auto_off_attempts < AUTO_OFF_QUERY_ATTEMPTS
        )
        if want_auto_off:
            self._auto_off_attempts += 1
            self._auto_off_timer = GLib.timeout_add(AUTO_OFF_QUERY_DELAY_MS, self._query_auto_off)
        self._sync_hardware()
        return GLib.SOURCE_CONTINUE

    def _query_auto_off(self):
        self._auto_off_timer = 0
        try:
            self.receiver.request_auto_off()
        except OSError:
            pass
        return GLib.SOURCE_REMOVE

    def _sync_hardware(self):
        receiver = self.receiver
        online = receiver is not None and receiver.online is True
        with self._muted(
            [
                (self._sidetone_row, self._sidetone_handler),
                (self._auto_off_row, self._auto_off_handler),
            ]
        ):
            self._sidetone_row.set_sensitive(online and receiver.sidetone is not None)
            if online and receiver.sidetone is not None:
                self._sidetone_row.set_selected(SIDETONE_LEVELS.index(receiver.sidetone))
            self._auto_off_row.set_sensitive(online and receiver.auto_off is not None)
            if receiver is not None and receiver.auto_off is not None:
                if receiver.auto_off not in self._auto_off_choices:
                    self._auto_off_choices = sorted({*AUTO_OFF_CHOICES, receiver.auto_off})
                    self._auto_off_row.set_model(
                        Gtk.StringList.new([auto_off_label(m) for m in self._auto_off_choices])
                    )
                self._auto_off_row.set_selected(self._auto_off_choices.index(receiver.auto_off))

    def _on_sidetone_selected(self, row, _param):
        if self._syncing or self.receiver is None:
            return
        try:
            self.receiver.set_sidetone(SIDETONE_LEVELS[row.get_selected()])
        except OSError:
            self._toast("Не вдалося змінити самопрослуховування")

    def _on_auto_off_selected(self, row, _param):
        if self._syncing or self.receiver is None:
            return
        try:
            self.receiver.set_auto_off(self._auto_off_choices[row.get_selected()])
        except OSError:
            self._toast("Не вдалося змінити таймер автовимкнення")

    def _on_grant_access(self, _banner):
        try:
            process = Gio.Subprocess.new(
                ["pkexec", "sh", "-c", UDEV_INSTALL, "sh", str(UDEV_RULE)], Gio.SubprocessFlags.NONE
            )
        except GLib.Error:
            self._toast("Не вдалося запустити pkexec")
            return
        process.wait_async(None, self._on_access_granted)

    def _on_access_granted(self, process, result):
        process.wait_finish(result)
        if process.get_exit_status() != 0:
            self._toast("Доступ не надано")
        elif self.receiver is None:
            self._open_receiver()

    # --- Мікрофон ---

    def _sync_microphone(self):
        mic = self.graph.nodes.get(self.graph.mic)
        volume = audio.get_volume(mic) if mic is not None else None
        self._mic_row.set_sensitive(volume is not None)
        if volume is not None and not self._mic_timer:
            with self._synced():
                self._mic_scale.set_value(min(volume, 1.0) * 100)

    def _on_mic_changed(self, _scale):
        if not self._syncing and not self._mic_timer:
            self._mic_timer = GLib.timeout_add(LIVE_UPDATE_MS, self._apply_mic_volume)

    def _apply_mic_volume(self):
        self._mic_timer = 0
        mic = self.graph.nodes.get(self.graph.mic)
        if mic is None or not audio.set_volume(mic, self._mic_scale.get_value() / 100):
            self._toast("Не вдалося змінити гучність мікрофона")
        return GLib.SOURCE_REMOVE

    # --- Звукові ефекти ---

    def _sync_effects(self):
        settings = self.settings
        available = effects.drc_available()
        with self._muted(
            [
                (self._effects_row, self._effects_handler),
                (self._surround_row, self._surround_handler),
                (self._drc_row, self._drc_handler),
            ]
        ):
            self._effects_row.set_active(settings.effects_enabled)
            self._surround_row.set_active(settings.surround)
            self._surround_row.set_sensitive(settings.effects_enabled)
            self._drc_row.set_selected(DRC_MODES.index(settings.drc))
            self._drc_row.set_sensitive(settings.effects_enabled and available)
            self._drc_row.set_subtitle(DRC_SUBTITLE if available else "Потрібен пакунок ladspa-swh-plugins")
        self._effects_row.set_sensitive(not self._effects_busy)
        usable = settings.effects_enabled and not self._effects_busy
        self._equalizer_group.set_sensitive(usable)
        # Нечутлива група сама не тьмяніє: без цього виглядає, ніби нею можна користуватися.
        self._equalizer_group.set_opacity(1.0 if usable else 0.55)

    def _reconcile_effects(self):
        """Приводить службу ефектів у відповідність до збережених налаштувань."""
        if self.settings.effects_enabled != effects.active():
            self._apply_effects()
        return GLib.SOURCE_REMOVE

    def _apply_effects(self):
        """Перезапускає або зупиняє службу ефектів згідно з налаштуваннями."""
        settings = self.settings
        graph = audio.snapshot()
        self.graph = graph
        self._effects_node = None
        if self._effects_wait:
            GLib.source_remove(self._effects_wait)
            self._effects_wait = 0
        settings.save()
        if settings.effects_enabled:
            settings.effects_target = graph.hw_sink
        self._effects_busy = True
        self._effects_row.set_subtitle(EFFECTS_BUSY)
        self._sync_effects()
        enabled = settings.effects_enabled

        def work():
            error = None
            try:
                if enabled:
                    effects.start(settings, graph)
                else:
                    effects.stop(graph)
            except effects.EffectsError as exc:
                error = str(exc)
            except OSError:
                error = "Не вдалося звернутися до системних служб"
            GLib.idle_add(self._on_effects_applied, error, enabled)

        threading.Thread(target=work, daemon=True).start()

    def _on_effects_applied(self, error, enabled):
        self._effects_busy = False
        self._effects_row.set_subtitle(EFFECTS_SUBTITLE)
        if error is not None:
            self._toast(error)
            if enabled:
                self.settings.effects_enabled = False
            self.settings.save()
        elif enabled:
            self._effects_tries = 30
            self._effects_wait = GLib.timeout_add(SERVICE_POLL_MS, self._wait_for_effects)
        self._sync_effects()
        return GLib.SOURCE_REMOVE

    def _wait_for_effects(self):
        self.graph = audio.snapshot()
        self._effects_node = self.graph.nodes.get(effects.SINK_NAME)
        if self._effects_node is not None:
            effects.adopt_default(self.graph)
            effects.set_gains(self._effects_node, self.settings.eq_gains)
        elif self._effects_tries > 0:
            self._effects_tries -= 1
            return GLib.SOURCE_CONTINUE
        else:
            self._toast("Служба ефектів не запустилася")
        self._effects_wait = 0
        return GLib.SOURCE_REMOVE

    def _on_effects_toggled(self, row, _param):
        if self._syncing:
            return
        self.settings.effects_enabled = row.get_active()
        self._apply_effects()

    def _on_drc_selected(self, row, _param):
        if self._syncing:
            return
        self.settings.drc = DRC_MODES[row.get_selected()]
        self._apply_effects()

    def _on_surround_toggled(self, row, _param):
        if self._syncing:
            return
        if row.get_active() and not effects.hrir_ready():
            self._download_hrir()
            return
        self.settings.surround = row.get_active()
        self._apply_effects()

    def _download_hrir(self):
        self._surround_row.set_sensitive(False)
        self._surround_row.set_subtitle(SURROUND_DOWNLOADING)

        def work():
            try:
                effects.download_hrir()
            except Exception:  # мережа, диск, пошкоджений файл
                GLib.idle_add(self._on_hrir_downloaded, False)
            else:
                GLib.idle_add(self._on_hrir_downloaded, True)

        threading.Thread(target=work, daemon=True).start()

    def _on_hrir_downloaded(self, ok):
        self._surround_row.set_subtitle(SURROUND_SUBTITLE)
        if not ok:
            self._toast("Не вдалося завантажити імпульсні відгуки для об'ємного звуку")
            self._sync_effects()
            return GLib.SOURCE_REMOVE
        self.settings.surround = True
        self._apply_effects()
        return GLib.SOURCE_REMOVE

    # --- Еквалайзер ---

    def _preset_names_for(self, settings):
        names = [*PRESETS, *sorted(settings.eq_profiles)]
        if settings.eq_selected is None:
            names.append(UNSAVED)
        return names

    def _sync_equalizer(self):
        settings = self.settings
        if settings.eq_selected not in PRESETS and settings.eq_selected not in settings.eq_profiles:
            settings.eq_selected = None
        names = self._preset_names_for(settings)
        if names != self._preset_names:
            self._preset_names = names
            with self._muted([(self._preset_row, self._preset_handler)]):
                self._preset_row.set_model(Gtk.StringList.new(names))
                self._preset_row.set_selected(0)
        current = settings.eq_selected or UNSAVED
        with self._muted(
            [(self._preset_row, self._preset_handler)]
            + [(scale, handler) for scale, handler in zip(self._band_scales, self._band_handlers)]
        ):
            self._preset_row.set_selected(self._preset_names.index(current))
            for scale, gain in zip(self._band_scales, settings.eq_gains):
                scale.set_value(gain)
        for caption, gain in zip(self._band_values, settings.eq_gains):
            caption.set_label(band_caption(gain))
        self._delete_button.set_sensitive(settings.eq_selected in settings.eq_profiles)

    def _on_band_changed(self, scale, index):
        if self._syncing:
            return
        gain = clamp_gain(scale.get_value())
        if gain != scale.get_value():
            # Округлення до кроку сітки: підправляємо повзунок без повторного сигналу,
            # але зберігаємо саме округлене значення.
            with self._muted([(scale, self._band_handlers[index])]):
                scale.set_value(gain)
        if index < len(self._band_values):
            self._band_values[index].set_label(band_caption(gain))
        settings = self.settings
        if settings.eq_gains[index] == gain:
            return
        settings.eq_gains[index] = gain
        if settings.eq_selected is not None:
            settings.eq_selected = None
            self._sync_equalizer()
        self._gains_changed()

    def _on_preset_selected(self, row, _param):
        if self._syncing:
            return
        position = row.get_selected()
        if not 0 <= position < len(self._preset_names):
            return
        name = self._preset_names[position]
        gains = PRESETS.get(name) or self.settings.eq_profiles.get(name)
        if gains is None or (name == self.settings.eq_selected and self.settings.eq_gains == list(gains)):
            return
        self.settings.eq_selected = name
        self.settings.eq_gains = list(gains)
        self._sync_equalizer()
        self._gains_changed()

    def _gains_changed(self):
        if not self._live_timer:
            self._live_timer = GLib.timeout_add(LIVE_UPDATE_MS, self._apply_gains)
        if self._save_timer:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(SAVE_DELAY_MS, self._save_gains)

    def _apply_gains(self):
        """Передає підсилення запущеному фільтру без перезапуску служби."""
        self._live_timer = 0
        gains = self.settings.eq_gains
        if not self.settings.effects_enabled or self._effects_wait or self._effects_busy:
            return GLib.SOURCE_REMOVE
        if self._effects_node is None or not effects.set_gains(self._effects_node, gains):
            # Службу могло перезапустити від'єднання приймача — шукаємо вузол наново.
            self.graph = audio.snapshot()
            self._effects_node = self.graph.nodes.get(effects.SINK_NAME)
            if self._effects_node is not None:
                effects.set_gains(self._effects_node, gains)
        return GLib.SOURCE_REMOVE

    def _save_gains(self):
        self._save_timer = 0
        self.settings.save()
        if self.settings.effects_enabled and self.settings.effects_target:
            effects.write_config(self.settings)
        return GLib.SOURCE_REMOVE

    def _on_save_profile(self, _button):
        settings = self.settings
        entry = Adw.EntryRow(title="Назва профілю", activates_default=True)
        if settings.eq_selected in settings.eq_profiles:
            entry.set_text(settings.eq_selected)
        rows = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        rows.append(entry)
        dialog = Adw.AlertDialog(heading="Зберегти профіль", extra_child=rows)
        dialog.add_response("cancel", "Скасувати")
        dialog.add_response("save", "Зберегти")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def name():
            return entry.get_text().strip()

        def validate(*_args):
            dialog.set_response_enabled("save", bool(name()) and name() not in PRESETS and name() != UNSAVED)

        def on_response(_dialog, response):
            if response == "save":
                settings.eq_profiles[name()] = list(settings.eq_gains)
                settings.eq_selected = name()
                settings.save()
                self._sync_equalizer()

        entry.connect("changed", validate)
        dialog.connect("response", on_response)
        validate()
        dialog.present(self)

    def _on_delete_profile(self, _button):
        settings = self.settings
        if settings.eq_profiles.pop(settings.eq_selected, None) is not None:
            settings.eq_selected = None
            settings.save()
            self._sync_equalizer()


def run():
    app = Adw.Application(application_id=APP_ID)

    def on_activate(app):
        (app.props.active_window or Window(app)).present()

    app.connect("activate", on_activate)
    return app.run(None)
