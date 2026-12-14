# Arctis 9 для Linux

[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)

**SteelSeries Arctis 9 на Linux:** заряд, 10-смуговий еквалайзер із пресетами й
профілями, віртуальний об'ємний звук 7.1, динамічний діапазон, гучність
мікрофона, самопрослуховування й таймер автовимкнення — у звичайному вікні
GNOME (GTK 4 + libadwaita).

*Arctis 9 for Linux: battery level and every SteelSeries GG setting that this
headset supports — 10-band EQ with presets and custom profiles, virtual 7.1,
dynamic range compression, microphone volume, sidetone and auto power-off.
GTK4/libadwaita app built on PipeWire.*

![Вікно програми](docs/screenshot.png)

## English

Arctis 9 for Linux is a GTK4/libadwaita app for the SteelSeries Arctis 9 USB
headset. It shows the battery level and controls everything the headset
supports itself (sidetone, auto power-off), plus a system-wide 10-band EQ,
virtual 7.1 surround and dynamic-range compression through PipeWire — no
Windows or SteelSeries GG required.

Fedora:

```bash
sudo dnf install python3-gobject gtk4 libadwaita pipewire wireplumber ladspa-swh-plugins
git clone https://github.com/Woelian/Arctis9DriverLinux.git
cd Arctis9DriverLinux
./install.sh        # menu entry + udev rule; asks for your password
./arctis9-settings  # or launch "Arctis 9" from the app grid
```

The equalizer, surround and compressor run in a `systemd --user` service bound
to the receiver, so they keep working after the window is closed. DTS
Headphone:X itself is a Windows-only driver; the virtual 7.1 convolves the
channels with a DTS HRIR from HeSuVi. See the Ukrainian sections below for
details, wiring and limitations.

## Що вміє

| Налаштування | Де виконується | Стан |
|---|---|---|
| Заряд і заряджання | драйвер ядра `hid-steelseries-arctis` → sysfs | працює |
| Еквалайзер 10 смуг (31 Гц – 16 кГц) | PipeWire | працює |
| Пресети Flat, Bass Boost, Focus, Smiley | PipeWire | криві SteelSeries GG |
| Пресети Music, Immersion | PipeWire | наближення пресетів Sonar до 10 смуг |
| Власні профілі еквалайзера | PipeWire | працює |
| Об'ємний звук 7.1 | PipeWire + згортка з HRIR | працює |
| Динамічний діапазон Off / Low / Medium / High | PipeWire + компресор SC4 | працює |
| Гучність мікрофона | PipeWire (програмна) | працює |
| Самопрослуховування Off / Low / Medium / High | команда в самі навушники | працює |
| Таймер автовимкнення (вимкнено, 5, 10, 15, 30, 45, 60 хв) | команда в самі навушники | працює |

## Встановлення

Перевірено на Fedora 45 з GNOME (Wayland) і PipeWire 1.6. На інших дистрибутивах
із PipeWire теж має працювати, але шляхи до пакунків інші.

### 1. Залежності

Fedora:

```bash
sudo dnf install python3-gobject gtk4 libadwaita pipewire wireplumber
# компресор для «Динамічного діапазону» (необов'язково)
sudo dnf install ladspa-swh-plugins
```

Debian/Ubuntu (назви пакунків):

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 pipewire wireplumber
sudo apt install ladspa-swh-plugins
```

Потрібен також драйвер ядра `hid-steelseries-arctis`, який читає заряд
(у ядрі Linux 6.x він уже є). Перевірити:

```bash
ls /sys/class/power_supply/ | grep steelseries
```

### 2. Програма

```bash
git clone https://github.com/Woelian/Arctis9DriverLinux.git
cd Arctis9DriverLinux
./install.sh
```

Інсталятор:

* перевіряє залежності;
* ставить ярлик «Arctis 9» у меню програм і теку програми в ньому;
* встановлює правило udev, яке дає поточному користувачу доступ до керівного
  HID-інтерфейсу приймача (самопрослуховування й таймер). Для цього кроку
  знадобиться пароль адміністратора — через `pkexec` або `sudo`.

Програма працює просто з цієї теки, без копіювання в систему. Якщо перемістити
теку — запустіть `./install.sh` ще раз, щоб оновити шлях у ярлику.

### 3. Запуск

З меню програм — «Arctis 9», або з терміналу:

```bash
./arctis9-settings          # вікно налаштувань
./arctis9-settings --text   # заряд одним рядком, код виходу 1, якщо недоступний
```

Після першого ввімкнення «Об'ємного звуку» програма завантажить файл
імпульсних відгуків (≈4 МБ) у `~/.local/share/arctis9/`.

## Як користуватися

* **Еквалайзер** змінюється на льоту: повзунки діють одразу, без перезапуску
  служби. Пресет вибирається зі списку; кнопка з дискетою зберігає поточні
  підсилення як власний профіль, кошик — видаляє його. Щойно ви зсуваєте смугу
  пресета, з'являється пункт «Власні налаштування».
* **Обробка звуку** — головний вимикач. Коли вона вимкнена, еквалайзер і
  компресор недоступні, а звук іде на навушники напряму.
* **Об'ємний звук** вмикає віртуальний 7.1 (згортка з HRIR DTS Headphone:X).
  Працює для всього звуку системи, не лише для ігор.
* **Динамічний діапазон** — компресор: вирівнює різницю між тихими й гучними
  звуками. Потребує `ladspa-swh-plugins`.
* **Гучність мікрофона** — програмна, у PipeWire.
* **Самопрослуховування** і **автовимкнення** — справжні команди в навушники,
  тому діють і без комп'ютера, поки їх не змінити.

Ефекти тримає окрема служба `arctis9-effects.service` (`systemd --user`),
прив'язана до звукової карти приймача. Вона вмикається разом із «Обробкою
звуку», стартує при під'єднанні приймача і працює без відкритого вікна.

## Чого немає і чому

**Еквалайзера й 7.1 у самих навушниках Arctis 9 немає.** У специфікації
SteelSeries для цієї моделі рівно два налаштування — самопрослуховування й
таймер автовимкнення; кадр стану приймача містить лише рівень
самопрослуховування; а GG описує еквалайзер Arctis 9 як system-wide, тобто
обробку на комп'ютері. Тому еквалайзер, об'ємний звук і компресор зроблені в
PipeWire, на весь звук системи — так само, як GG робить це у Windows.

**DTS Headphone:X v2.0 як технологія недоступний** — це закритий драйвер лише
для Windows. Замість нього вмикається віртуальний 7.1: згортка каналів
FL/FR/FC/LFE/RL/RR/SL/SR з імпульсними відгуками DTS Headphone:X із набору
HeSuVi (14 каналів, 48 кГц). Файл завантажується під час першого ввімкнення
об'ємного звуку; це знімок пропрієтарної технології, його ліцензійний статус
нечіткий, тому в репозиторії його немає.

**Auto-Flatten EQ не потрібен.** У GG це вимикач, який глушить апаратний
еквалайзер, коли поруч працює Sonar, щоб звук не оброблявся двічі. Тут
еквалайзер один, тож подвійної обробки не буває.

**Bluetooth-режим навушників не керується.** Приймач USB не бачить
BT-з'єднання, тому ні заряд, ні налаштування в ньому недоступні.

## Як це влаштовано

* **Заряд** читається з `/sys/class/power_supply/steelseries_headset_battery_*`.
  Вимкнені навушники драйвер позначає станом `Unknown`, тому застарілий
  відсоток не показується.
* **Ефекти** — віртуальний вихід «Arctis 9 (ефекти)». Його тримає служба
  `arctis9-effects.service` (`systemd --user`), прив'язана до звукової карти
  приймача (`BindsTo`/`WantedBy`): стартує разом із нею і зупиняється, коли
  приймач від'єднано. Тому ефекти діють і без відкритого вікна, а після
  перепідключення відновлюються самі.
* **Еквалайзер оновлюється на льоту** через `pw-cli set-param`: без
  перезапуску служби й без клацань. Разом із підсиленням смуг програма
  притишує сигнал на стільки, скільки додає найвища точка реальної АЧХ, щоб
  підняті смуги не спричиняли кліпінгу.
* **Самопрослуховування й таймер** — команди в приймач через `/dev/hidraw*`:
  `06 00 <рівень>` (c0…fd), `04 00 <секунди>` (два байти), `90 00` — зберегти.
  Стан приймач надсилає сам кожні 3 с, програма його лише слухає.
* Налаштування: `~/.config/arctis9/settings.json`; конфігурація ланцюжка:
  `~/.config/arctis9/effects.conf`; служба:
  `~/.config/systemd/user/arctis9-effects.service`.

## Відомі обмеження

* Гучність мікрофона — програмна, у PipeWire. Апаратний мікшер пристрою
  окремий і лишається на 100 %.
* Таймер читається одним запитом до приймача, і драйвер ядра на мить показує
  навушники вимкненими. Програма ставить запит перед опитуванням драйвера й не
  вірить одному зчитуванню, але системний індикатор заряду може зрідка
  блимнути.
* Якщо в системі є інші застосунки для Arctis (наприклад, Arctis Manager із
  його `lam-daemon`), вони теж звертаються до приймача і можуть перебивати
  самопрослуховування, таймер або типові пристрої виводу.

## Перевірки

* Еквалайзер: підсилення на кожній смузі виміряно тонами на порожньому виході —
  розбіжність із розрахунком ≤ 0,14 дБ, канали однакові.
* Компресор: різниця між тихим (−40 дБ) і гучним (−3 дБ) тоном стискається з
  37,0 дБ до 30,4 / 24,2 / 16,8 дБ для Low / Medium / High.
* Об'ємний звук: тон лише в лівій колонці 7.1 дає 4 мс різниці прибуття між
  вухами, лише в правій — дзеркально; центр і сабвуфер — посередині.
* Команди приймача: перевірені на імітації hidraw (пакети, межі кадрів,
  від'єднання), самопрослуховування й таймер — на справжніх навушниках.

## Видалення

```bash
systemctl --user disable --now arctis9-effects.service
rm -rf ~/.config/arctis9 ~/.local/share/arctis9
rm -f ~/.config/systemd/user/arctis9-effects.service
rm -f ~/.local/share/applications/local.Arctis9.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/local.Arctis9.svg
sudo rm -f /etc/udev/rules.d/70-arctis9.rules
sudo udevadm control --reload
```

## Ліцензія

Код — GPL-3.0 (див. [LICENSE](LICENSE)). Файл HRIR для об'ємного звуку
завантажується зі стороннього репозиторію і не входить до цього проєкту; його
права належать власникам DTS/SteelSeries.
