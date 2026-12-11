# Gaming Controller Access

Grab your controller and jump into *any* keyboard-only game. **Gaming Controller Access** is a cross-platform add-on for **NVDA** and **Linda** that turns your game controller into a customizable keyboard on **Windows** and **Linux**.

## Why Use Gaming Controller Access?

Do you love audio games? Maybe you picked up a controller just to play *The Vale*, had a blast, and then watched that controller sit in your drawer collecting dust—because almost no audio games support controllers out of the box.

That exact frustration is why **Gaming Controller Access** exists. It brings your controller right back out of the drawer so you can play *any* keyboard-only audio game, indie title, or desktop app with the controller you already own.

## What It Does

* **Per-Application Profiles:** Every game or app gets its own profile. Pair the game's keyboard shortcuts with your favorite controller buttons, and the add-on automatically switches profiles the moment you focus that game.
* **Play Any Game with Your Controller:** Map single buttons, multi-button combos (like `LB + A`), or analog stick and trigger movements to any keyboard key or shortcut—including `Escape`, `Tab`, `Enter`, function keys, and `Ctrl` / `Shift` / `Alt` / `Windows` combinations.
* **Smart Analog Percentage Learning:** When you push an analog stick or trigger during setup, the add-on measures how far you pushed it and snaps it to the nearest **5%**. That means you can bind a gentle **40% push** to walk (`w`) and a **100% full push** to sprint (`shift+w`) on the exact same stick—with a 40 ms settle window and release hysteresis so inputs never flicker.
* **Visible Window Picker:** No need to hunt down `.exe` or process names. Just pick your running game straight from the list of currently visible windows (including Wine/Bottles games and recently focused windows).
* **Export and Import Profiles:** Built the perfect layout for your favorite game? Export it as a `.json` file to back it up or share it with friends, and import anyone else's profile in seconds.
* **Cross-Platform Out of the Box:** Runs natively on **Windows** (XInput for Xbox controllers, plus WinMM fallback for generic USB gamepads) and **Linux** (`evdev` with hot-plug support).

## Requirements

* **Screen Reader:** NVDA or Linda (`2024.1.0` to `2026.3.1`)
* **Operating System:** Windows or Linux
* **Linux Permission Note:** Make sure your user account has read access to `/dev/input/event*` devices (usually by adding your user to the `input` group).

## Installation

1. Download or build `gamingControllerAccess-0.1.0.nvda-addon`.
2. Open the `.nvda-addon` file to install it into **NVDA** or **Linda**.
3. Restart NVDA or Linda when prompted.

## Step-by-Step Setup Guide

1. **Connect Your Controller:** Plug in your controller or pair it over Bluetooth.
2. **Open Settings:** Open **NVDA Settings** or **Linda Settings**, then find and select **Gaming Controller Access**.
3. **Create a Profile for Your Game:**
   * Press **Create**.
   * Select your game from the **Currently visible windows** list and press **Continue**.
4. **Bind Your Controls:**
   * In the Profile Editor, press **Add Binding**.
   * **Step 1 (Keyboard):** Press the keyboard key or shortcut the game uses (for example, `space`, `w`, or `control+s`), then release.
   * **Step 2 (Controller):** Press the controller button, hold a combo, or push an analog stick or trigger to the depth you want, then release.
5. **Save and Play:** Press **OK** to save your profile. Switch back to your game, and your controller is ready to roll!

Whenever you want to tweak things, head back to **Gaming Controller Access** in Settings to **Edit**, **Export**, **Import**, or **Delete** any profile.

## Building and Testing

* **Build the `.nvda-addon` package:** `python3 build_addon.py`
* **Run unit tests:** `python3 -m unittest discover -s tests`

## License

This project is licensed under the **GNU General Public License v2.0 (GPL-2.0)** — see the [LICENSE](LICENSE) file for details.

## Author

**ashu-choudhury** — `me@ashuchoudhury.in`
