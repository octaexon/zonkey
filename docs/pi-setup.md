# Setting up the Raspberry Pi

How to set up a Raspberry Pi 3 Model B for zonkey from a blank SD card, wire
the hardware, and check that the car works. The design notes behind these
choices are in [design.md](design.md) §15.

Commands marked **(Mac)** run on your computer, the rest on the Pi. Any
macOS or Linux computer works; the steps assume macOS.

## What you need

- A Raspberry Pi 3 Model B and a 5 V / 2.5 A micro-USB power supply.
- A microSD card of 16 GB or more, and a card reader for your computer.
- A PS3 controller (DualShock 3) and a mini-USB cable.
- A 2.4 GHz Wi-Fi network: the Pi 3 can't use 5 GHz.
- The car: a PCA9685 PWM board, a steering servo, an ESC, and a Pi camera
  module.

## 1. Create an SSH key (Mac)

If `~/.ssh/id_ed25519.pub` doesn't exist yet:

```sh
ssh-keygen -t ed25519
```

Accept the default location. A passphrase is optional; macOS can remember it.

## 2. Flash the SD card (Mac)

1. Install and open [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
2. **Device:** Raspberry Pi 3. **OS:** Raspberry Pi OS (other) →
   **Raspberry Pi OS Lite (64-bit)**, the Trixie release. 64-bit is needed for
   the LiteRT wheels later, and Trixie ships numpy 2.x like zonkey (on
   Bookworm, apt's camera libraries are built for numpy 1.x and may not load).
3. **Storage:** the SD card. It will be erased, so check it's the right disk.
4. When Imager offers to customise the settings, set:
   - **Hostname:** `zonkey` (the rest of this guide assumes it)
   - **Username:** `pi`, and a new password
   - **Wi-Fi:** network name, password and country
   - **Locale:** time zone and keyboard layout
   - **SSH:** enabled, public-key authentication only, with the contents of
     `~/.ssh/id_ed25519.pub` (`pbcopy < ~/.ssh/id_ed25519.pub` copies it)
5. Write the card, put it in the Pi and power it on. The first boot takes a
   few minutes.

## 3. Log in and update

**(Mac)**

```sh
ssh pi@zonkey.local
```

If `zonkey.local` isn't found, wait a minute, or use the Pi's IP address from
your router's device list.

On the Pi:

```sh
sudo apt update && sudo apt full-upgrade -y
vcgencmd get_throttled     # 0x0 means the power supply is fine
sudo reboot
```

Anything other than `0x0` means the Pi isn't getting enough power. Fix that
first: an underpowered Pi 3 fails in ways that look like software bugs.

## 4. Install zonkey

```sh
sudo raspi-config nonint do_i2c 0       # turn on I2C for the PCA9685
sudo apt install -y git i2c-tools python3-picamera2 python3-dev build-essential bluez \
    --no-install-recommends
sudo usermod -aG bluetooth pi           # takes effect at the next login
curl -LsSf https://astral.sh/uv/install.sh | sh
exec $SHELL                             # so the shell finds uv

git clone https://github.com/octaexon/zonkey.git
cd zonkey
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --extra pi                      # takes a few minutes on a Pi 3
```

`picamera2` comes from apt, so the environment must use the system Python and
see its packages: that's what the `uv venv` options do. Nix isn't used on the
Pi.

To try a branch that isn't merged yet, run `git switch BRANCH` before
`uv sync`.

## 5. Connect the hardware

Power off first (`sudo poweroff`, then unplug).

- **Camera:** the ribbon goes into the slot between the HDMI and audio ports,
  contacts facing the HDMI port. Official v1 and v2 modules are detected
  automatically.
- **PCA9685 to the Pi:**

  | PCA9685 | Pi pin |
  |---|---|
  | VCC | 1 (3.3 V) |
  | SDA | 3 |
  | SCL | 5 |
  | GND | 6 |

- **On the PCA9685:** the ESC on channel 0 and the steering servo on
  channel 1, as in `cars/example.yml`. The ESC's red wire powers the servo
  rail: don't connect the Pi's 5 V to the board's V+.

## 6. Check the hardware

```sh
/usr/sbin/i2cdetect -y 1        # 40 should appear (70 often does too)
rpicam-hello --list-cameras     # the camera should be listed
groups                          # should include i2c, video, input and bluetooth
```

If `rpicam-hello` is missing: `sudo apt install -y rpicam-apps-lite`.

## 7. Pair the PS3 controller

1. Plug the controller in with the USB cable and run `sudo bluetoothctl`.
2. When it asks to authorise the controller's service, type `yes`.
3. Type `trust` and the controller's address from the output (`XX:XX:…`),
   then `exit`.
4. Unplug the cable and press the PS button.

If the controller connects and drops straight away, BlueZ is rejecting it:

```sh
sudo sed -i 's/^#\?ClassicBondedOnly=.*/ClassicBondedOnly=false/' /etc/bluetooth/input.conf
sudo systemctl restart bluetooth
```

Some PS3 controller clones don't pair this way at all.

## 8. Test the car

Run these stages in order: each depends on the one before. **Keep the wheels
off the ground for stages 4 and 5** (put the car on a box).

### Stage 1: the libraries load

```sh
uv run zonkey check cars/example.yml
uv run python -c "import picamera2, evdev, adafruit_pca9685; print('ok')"
```

Pass: the wiring table and `ok` print. A numpy error from `picamera2` means
the numpy clash described in step 2.

### Stage 2: the controller

```sh
uv run zonkey gamepad
```

Pass:

- The left stick prints `left_x` from `-1.00` (left) to `+1.00` (right).
- The right stick pushed **up** prints `right_y` going to `+1.00`.
- Cross, Triangle and Start print `cross`, `triangle` and `start`.
- Switching the controller off prints "waiting"; pressing PS reconnects it.

Wrong or missing names are fixed in `src/zonkey/gamepads/ps3.yml`, not in
code.

### Stage 3: the camera

Point the camera at something clearly red:

```sh
uv run python -c "
from zonkey.hw.pi_camera import PiCamera2
c = PiCamera2(); c.start()
f = c.read(); print(f.image.shape, f.image.reshape(-1, 3).mean(0).round())
c.stop()"
```

Pass: the shape is `(120, 160, 3)` and the **first** of the three numbers is
the largest, which confirms the colour order is R, G, B.

### Stage 4: calibration

```sh
uv run zonkey calibrate cars/example.yml
```

| Key | Does |
|---|---|
| `,` `.` | pulse −10 / +10 µs |
| `<` `>` | −1 / +1 µs |
| `[` `]` | −50 / +50 µs |
| Enter | accept |
| `s` | keep the current value |
| `q` | quit without saving |

- **Steering** asks for centre, left, right: wheels straight, then full left
  and full right, just before the servo strains or buzzes.
- **Throttle** asks for neutral, forward, reverse. At neutral the wheels must
  not creep. For forward and reverse, choose where the wheels **start** to
  turn steadily; `max_forward` and `max_reverse` limit the speed.

Pass: the servo and wheels follow the keys, the throttle returns to neutral
between steps, and the values are saved to `cars/example.calibration.yml`.

Many car ESCs treat the first reverse signal as a brake and only reverse after
neutral and a second reverse signal. That's the ESC, not zonkey.

To keep the calibration in git, copy it back **(Mac)**:

```sh
scp pi@zonkey.local:zonkey/cars/example.calibration.yml cars/
```

### Stage 5: driving, wheels off the ground

```sh
uv run zonkey drive cars/example.yml
```

| Do | Expected |
|---|---|
| Start it | Wheels stay still; the ESC beeps as it arms |
| Left stick | The wheels steer the matching way |
| Right stick up | Wheels spin forward at moderate speed |
| Cross | Wheels stop and the sticks do nothing |
| Start, right stick pushed | Still stopped |
| Start, right stick centred | Driving works again |
| Triangle | Stops (pilot mode has no pilot yet); twice more returns to user mode |
| Controller off while driving | Wheels stop within about a third of a second |
| Ctrl-C | Wheels stop and a timing table prints |

In the timing table, **overruns** should be 0 or close to it: that means the
Pi 3 keeps up with the 20 Hz loop.

### Stage 6: on the ground

Drive slowly in an open space. Steering centre should run straight. If the car
is too fast, lower `max_forward` in `cars/example.calibration.yml`.

## Reading an old SD card

An old card's files can be read without its password. With the new system
running, put the old card in a USB card reader plugged into the Pi:

```sh
lsblk                        # find the old card's root partition, e.g. sda2
sudo mount /dev/sda2 /mnt
ls /mnt/home/pi/
sudo umount /mnt             # when done
```
