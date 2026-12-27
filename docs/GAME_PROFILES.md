# Game Profiles (Beta)

[Set up](#set-up) · [Defaults and exceptions](#default-gaming-profile) · [Detection](#game-detection) · [Troubleshooting](#troubleshooting)

Use one mouse profile for your desktop and another for games. ATK Control switches between slots already on your mouse. Game links and profile names stay on this computer.

## Set up

1. **Prepare your slots.** In **Game Profiles**, clicking a slot switches the mouse immediately. Set up your gaming slot using **DPI**, **Performance** and **Buttons**, then switch back to your everyday slot.
2. **Check the active slot.** This example starts on **Profile 2** for everyday use and switches to **Profile 1** for games.
3. **Link a game.** Choose **Scan for games** on a native install or **Add game** to add one yourself. Pick **Profile 1** beside the game.
4. **Try it.** Under **When a linked game starts**, select **Ask me** and allow detection. Keep ATK Control running, launch your game as usual and choose **Use Profile 1** when prompted. Click **End and restore** when you finish.

<img src="screenshots/game-profiles.png" width="740" alt="Profile 2 is active. Amber Summit has launched and ATK Control offers to use Profile 1.">

**Prefer manual control?** Choose a **Gaming slot** and click **Start gaming session**. No game link is needed. **Keep Slot 1** ends the session on Profile 1. **End and restore Slot 2** returns to Profile 2.

**Optional names.** The tiles show **Slot 1** through **Slot 4**. Menus call them **Profile 1** through **Profile 4**. To rename one, open **Profile options → Onboard profiles → View or rename**, type a name such as **Competitive** and click **Save name**. Clear the name to restore its numbered label.

## Default gaming profile

Open **Profile options → Default gaming profile** and choose **Profile 1**. New games added to your library will follow it. To include existing unlinked games, tick the box before clicking **Apply**.

<img src="screenshots/game-default.png" width="372" alt="Confirmation with the optional box for existing unlinked games unchecked.">

| Choose beside a game | What happens |
| --- | --- |
| **Default · Profile 1** | Follows your default, even if you change it later. |
| **Profile 3** | Keeps its own slot even when the default changes. |
| **Keep current** | Skips linked-game switching for this title. |

The default applies only to library entries. **Ask me** uses your assignments. It does not guess a profile from the game’s genre.

### Find games by profile

Choose **All profiles → Profile 1** to see its games, including those following the default. Narrow the list by title or **All sources**. Filtering leaves the active slot alone.

<img src="screenshots/game-filter.png" width="700" alt="The filter for Profile 1 shows direct assignments and a game following the default.">

## Game detection

| When a linked game starts | What happens |
| --- | --- |
| **Do nothing** (default) | Linked-game monitoring stays off. |
| **Ask me** | You decide whether to switch and when to return. |
| **Switch** | Eligible games switch automatically. About five seconds after the last linked game closes, the mouse returns to the slot you started on. |

**Switch** needs a writable mouse with a stable identity and a supported launch signal. Alt-Tab leaves the session running. A manual slot change or settings edit cancels automatic return.

- **Native Linux** can switch using Steam activity (including Proton) or an exact native executable. Direct Wine, ROM and Steam scope matches can only suggest a profile. Scanning a launcher can find more games than ATK Control can detect at launch.
- **Flatpak** supports manual sessions and optional GameMode switching. Host library scanning and individual game detection are unavailable.
- **Start automatically with GameMode** uses one gaming slot for any GameMode activity, including other apps. This separate option starts off disabled.

## Troubleshooting

| Problem | Try this |
| --- | --- |
| **Switch** is unavailable | Wake the mouse and check **Device**. A receiver alone may not identify the mouse. Try a manual session. |
| A game never triggers a switch | Check its assignment. Start Steam, then ATK Control, then the game. For other launchers, use the pencil to check the executable. |
| A game moved | Scan again. If two entries remain, verify the new file and assignment before removing the old entry. |
| The mouse stayed on the gaming slot | Close any other linked games. After an interruption, choose **Review previous session** and check the current slot before restoring. |

[Detection and compatibility reference](GAME_PROFILES_REFERENCE.md) · [More screenshots](SCREENSHOTS.md) · [All guides](README.md)
