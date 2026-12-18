PARTS MALL POTCHEFSTROOM - SHOP APP (version 2.2)
===================================

THE EASY WAY: ONE ICON (recommended for the shop)
The developer builds a packaged program. The shop copies that one folder to the PC and double-clicks the
program once. It offers a desktop icon and to start with Windows. After that the app opens from the icon in
its own window, with no black window and no Python. See HOW TO START.txt in that folder.
The steps below are for running from this source folder instead (the developer's own PC).

SET UP FROM SOURCE (once)
1. Copy this whole folder somewhere permanent, e.g. Documents.
2. Install Python from https://www.python.org/downloads/ if the PC does not have it.
   On the first install screen tick "Add python.exe to PATH".
3. Double-click "1 Install (first time only).bat" (needs internet this one time).
4. Double-click "2 Start Shop App.bat".
   A black window opens and the app appears in the browser. KEEP THE BLACK WINDOW OPEN.
5. The first screen asks you to create the owner's login. Leave "Load sample data"
   ticked to try the app; delete the sample data later on Settings.

EVERY DAY
- Double-click "2 Start Shop App.bat". Close the black window to stop.
- Leave the app open in the browser all day. It rests on the profile screen: a person taps their
  name, types their 4-digit PIN and is on the Part Sale page. "Lock" (top right) goes back to it,
  and the app does that by itself after 5 unused minutes (change this on Settings).
- To have the app start by itself whenever the PC is switched on, double-click
  "4 Start by itself when the PC switches on (optional).bat" once. Double-click it again to undo.

PEOPLE (Settings > People and sign-in)
- Assistant: sells, captures deliveries, records returns, adds suppliers.
- Manager: also approves refunds and extra discounts with their own password, counts stock, cancels
  a sale, corrects how it was paid, sends goods back to a supplier, records shop expenses.
  A manager never sees profit, totals, reports or settings.
- Owner: everything. The owner always signs in with the full password, never a PIN.
- Ten wrong PINs switch that PIN off until the person signs in with their password.

SENDING REPORTS WHEN THE OWNER IS AWAY
- The owner sets a "report password" once on Settings and gives it to the accountant by phone.
- Any staff member can then open "Send Reports", download the owner report (PDF) or the accountant
  pack (Excel) and send it by WhatsApp or email. The files only open with that password; staff
  cannot read them. Every download is written in the activity log.
- The app itself cannot be opened from outside the shop.
- By default the app only opens on this computer. To use it from other PCs or phones on the
  shop Wi-Fi, switch that on under Settings > Security (or use start file 3), restart the app,
  and open the address shown in the black window (it looks like http://192.168.x.x:8080).
  Windows may ask to allow access the first time; choose "Allow" on private networks.

KEEPING IT SAFE
- Give every person their own login and their own PIN. Never share the owner's password.
- The app asks "are you sure?" when a price, quantity or cost looks like a typing slip, and refuses
  the impossible ones. Read the question before pressing the green button.
- Do not let the browser save the owner's password on a shop computer.
- Only allow other devices on the shop's own password-protected Wi-Fi, never a guest network:
  the connection between devices is not encrypted.
- Put a Windows password on the shop computer. Anyone who can open its files can copy the data.
- Settings > System check shows if the data file is healthy and if the activity log was altered.

YOUR DATA IS IN ONE PLACE
- Everything is stored in the "data" folder next to the app (data/shop.db).
- A backup is saved automatically once a day in data/backups (last 30 days kept).
- Settings > System check shows whether the data file is healthy and when the last backup ran.
- Also download a backup from Settings now and then and keep it off the PC (USB or cloud).
- To move to a new PC: copy the whole folder, including "data".

RESTORE A BACKUP
1. Close the black window so the app is stopped.
2. In the "data" folder, rename shop.db to shop-broken.db. Delete shop.db-wal and shop.db-shm if they exist.
3. Copy the newest file from data/backups into "data" and rename the copy to shop.db.
4. Start the app again. Anything entered after that backup was made will need to be entered again.

THE LOOK OF THE APP
- Settings > Look of the app. "Daylight" is the standard look: light and high-contrast for ordinary shop screens.
  Green means fine, amber means check or get approval, red means stop. Every status also has a word and a shape.
- On Part Sale, the coloured bar under the price shows how far the price can drop before a reason is needed.
- Small animations can be switched off on the same page if the computer is very old.

REPORT A PROBLEM
- "Report a problem" is at the bottom of every page. Anyone can write what went wrong and add a picture of the screen
  (Windows key + Shift + S, then Ctrl + V on that page).
- The app then gives one file to send to the developer by WhatsApp or email. It holds the description, the picture
  and technical details. It holds no sales, prices or customer details.
- Nothing is sent by itself. The owner's Home page shows how many reports have not been sent yet.

IF SOMETHING GOES WRONG
- A page that fails shows a message and the app keeps running; nothing is half-saved.
- The details are written to data/error.log. Send that file to the developer.
- Forgot the owner password? Another owner login can reset it on Settings.

Designed and built by Elvin Varghese (elvinvarghese15@gmail.com).
Fonts: Inter, Barlow and Barlow Condensed, SIL Open Font License (see the OFL-LICENSE files in static/fonts).
