**Master Prompt**

Act as an expert Google Sheets developer. I need you to build an automated Option Chain dashboard for 208 F&O eligible stocks and 3 indices (Nifty, Bank Nifty, and Fin Nifty) using data from Moneycontrol. Please provide the step-by-step instructions, sheet layouts, and exact formulas required for the following architecture:

**1. Dashboard Sheet (User Interface)**

- Create dropdowns for the user to select the "Stock/Index" and the "Expiry Date".
- Include a warning that selecting an invalid expiry date (like a random Friday for Nifty) will result in no data.
- Include a cell that fetches the current spot price and ticker of the selected asset using the `GOOGLEFINANCE` function.
- Display the final, cleaned option chain data here using a `QUERY` function, and apply conditional formatting to visually highlight different market buildups (e.g., Long Buildup, Short Covering).
- Add a prominent disclaimer that this sheet should not be used for high-frequency or small time-frame live trading, as the data has a two-level delay (Moneycontrol's own delay, plus Google Sheets' automated 1-hour refresh interval).

**2. Link Mapping Sheet (Backend)**

- Create a reference mapping table for all 208 stocks and the 3 indices. Do not include Midcap Nifty, as its spot price cannot easily be pulled.
- Moneycontrol's URL structure contains unique, random alphanumeric codes for different stocks that do not match NSE symbols (for example, APLLTD is mapped to BT09, and AUBANK is mapped to ASF2). Because of this, instruct me to manually map the base Moneycontrol Option Chain URLs for each asset rather than trying to automate the symbol mapping.
- Provide a formula using the `LEFT` and `LEN` functions to strip the last 10 characters (which represent the date in the URL) from the manual reference URL to create a "Constant URL" (e.g., `=LEFT(A2, LEN(A2)-10)`).
- Provide a formula to construct a "Dynamic URL" by concatenating the Constant URL with the user-selected Expiry Date, formatting the date strictly as `YYYYMMDD`.

**3. Base Sheet (Data Fetching & Transformation)**

- Use `VLOOKUP` or `XLOOKUP` to fetch the correct Dynamic URL from the Link Mapping sheet based on the user's dropdown selection.
- Use the `IMPORTHTML(url, "table", table_number)` function to pull the raw option chain data from that Dynamic URL.
- Transform the scraped data by wrapping the numerical columns in the `VALUE()` function. This is necessary because `IMPORTHTML` often pulls empty fields as dashes ("---"), which causes the `QUERY` function to treat the entire column as text.
- Create new columns to calculate the market interpretation using the `IFS` function. Apply standard logic for this: If "Change in LTP" is positive and "OI Change" is positive, output "Long Buildup". Provide the rest of the standard logic for Short Buildup, Long Unwinding, and Short Covering.

Please generate the complete Google Sheets formulas for these steps and provide a guide on how to link these three sheets together seamlessly.
