#!/usr/bin/env bash
# Встановлення Arctis 9: ярлик у меню програм і правило udev для доступу до
# керівного HID-інтерфейсу приймача.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
share=${XDG_DATA_HOME:-$HOME/.local/share}
apps=$share/applications
icons=$share/icons/hicolor/scalable/apps
rule=/etc/udev/rules.d/70-arctis9.rules

step() { printf '\n== %s\n' "$*"; }
warn() { printf 'Увага: %s\n' "$*" >&2; }
die() {
    printf 'Помилка: %s\n' "$*" >&2
    exit 1
}

[ -f "$here/arctis9-settings" ] || die "не знайдено $here/arctis9-settings — запускайте install.sh із теки програми"

step "Залежності"
python3 -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1"); from gi.repository import Gtk, Adw' 2>/dev/null ||
    die "потрібні python3-gobject, gtk4 і libadwaita (Fedora: sudo dnf install python3-gobject gtk4 libadwaita)"
command -v pw-dump >/dev/null || warn "не знайдено pw-dump: без PipeWire ефекти не працюватимуть"
if [ -e /usr/lib64/ladspa/sc4_1882.so ] || [ -e /usr/lib/ladspa/sc4_1882.so ]; then
    printf '  PipeWire і компресор є\n'
else
    printf '  PipeWire є; компресор відсутній — «Динамічний діапазон» буде недоступний\n'
    printf '  Fedora: sudo dnf install ladspa-swh-plugins\n'
fi

step "Ярлик у меню програм"
chmod +x "$here/arctis9-settings"
mkdir -p "$apps" "$icons"
sed "s|^Exec=.*|Exec=\"$here/arctis9-settings\"|" "$here/data/local.Arctis9.desktop" >"$apps/local.Arctis9.desktop"
cp "$here/data/local.Arctis9.svg" "$icons/local.Arctis9.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$apps" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$share/icons/hicolor" >/dev/null 2>&1 || true
printf '  %s\n' "$apps/local.Arctis9.desktop"

step "Правило udev (самопрослуховування й таймер)"
if [ -f "$rule" ] && cmp -s "$here/udev/70-arctis9.rules" "$rule"; then
    printf '  уже встановлене\n'
else
    apply_rule='
        install -m 644 "$1" /etc/udev/rules.d/70-arctis9.rules &&
        udevadm control --reload &&
        udevadm trigger --subsystem-match=hidraw &&
        udevadm settle'
    if command -v pkexec >/dev/null; then
        pkexec sh -c "$apply_rule" sh "$here/udev/70-arctis9.rules" ||
            die "не вдалося встановити правило (скасовано або немає прав)"
    elif command -v sudo >/dev/null; then
        sudo sh -c "$apply_rule" sh "$here/udev/70-arctis9.rules" ||
            die "не вдалося встановити правило"
    else
        die "потрібен pkexec або sudo, щоб встановити $rule"
    fi
    printf '  встановлене\n'
fi

step "Готово"
cat <<EOF
  Запуск: меню програм → «Arctis 9»
  Або:    $here/arctis9-settings
  Заряд:  $here/arctis9-settings --text

  Якщо вікно показує «Немає доступу до приймача», перепід'єднайте
  USB-приймач навушників (правило udev діє з моменту під'єднання).
EOF
