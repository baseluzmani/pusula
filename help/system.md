# System

## How data gets in {#flow}

Prices come in automatically through the day: FT for pension and other funds, Yahoo for shares, ETFs, FX and futures. Pension blends (composites) are rebuilt after each price run. Each evening at 22:30 a snapshot freezes the day's values, and at 23:00 the database is backed up.

Company filings and earnings dates are fetched when you press Check for new on Companies.

Trades, cash, the house value and the mortgage balance are entered by hand. Spending comes from bank statements and CSV files you upload.

## Where things live {#where}

- The app runs on the MiniPC at port 8060, as the `pusula` service.
- All data is in one database file: `~/data/funds.db`. Backups go to the `backups` folder next to it.
- Text from Tools is kept for a week: YouTube transcripts in `~/data/transcripts`, PDF text in `~/data/pdf_text`.
- Company reports are kept in `~/data/company_reports`. The nightly backup does not include them: filings can be downloaded again, files you uploaded cannot.
- The code is in `~/pusula`; job logs are in `~/pusula/logs`.
- These help pages are plain text files in `~/pusula/help`. Edit them and the change shows next time you open help.

## Schedule {#schedule}

Prices refresh every 15 minutes on weekdays from 08:00 to 21:00, with fuller runs morning, lunchtime and evening. US economic data (FRED) loads at 07:30 and UK gilt data (Bank of England) at 07:45. The app restarts itself at 07:15. The table below lists each job as the app knows it; Data → Importers runs any of them now, and Data → Run history shows how they went.

## Downloading tables {#csv}

Tables on the Portfolio tabs and some Spending tabs have a small **CSV** button by their title. It downloads what the table is showing, with the same filters, snapshot and Show closed setting, as a file that opens in Excel.

- Numbers are plain, with no £ signs, commas or "k". Percentages are decimals: 0.12 means 12%.
- Full names are used, never the shortened ones on screen. A compact view still downloads every column.
- Only the Portfolio → Portfolio and Portfolio → Summary files include a total row.

## Restarting and updating {#updating}

After changing code: run the tests, then `sudo systemctl restart pusula`. Never run the app from a terminal window; the service is the one that should be running.
