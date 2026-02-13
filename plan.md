# Implementation Plan: Price Data Storage and Caching

## Overview

Implement local storage of stock price data to reduce API calls to yfinance, improve performance, and enable offline access. The system will maintain 3 years of historical price data (configurable) and run nightly updates for all watchlist symbols.

## Goals

1. Store price data in the existing `daily_price_history` table
2. Fetch from yfinance only when local data is incomplete or stale
3. Run scheduled job to update all watchlist symbols overnight
4. Make lookback period configurable via environment variable
5. Maintain backward compatibility with existing API

## Database Schema

### Assumptions about `daily_price_history` table structure

Based on CLAUDE.md documentation, assuming the following schema:
```sql
investing.daily_price_history (
    symbol VARCHAR,
    date DATE,
    open DECIMAL,
    close DECIMAL,
    high DECIMAL,
    low DECIMAL,
    volume BIGINT,
    PRIMARY KEY (symbol, date)
)
```

**Note:** We should verify this schema exists and create it if needed, or adjust to match the actual schema.

## Components to Implement

### 1. Database Layer Extensions (`services/db.py`)

**New Functions:**

- `get_price_history(symbol: str, start_date: date, end_date: date) -> list[dict]`
  - Query price data from database for given symbol and date range
  - Return list of dictionaries with keys: date, open, high, low, close, volume
  - Return empty list if no data found

- `save_price_data(symbol: str, price_data: list[dict])`
  - Insert or update price records for a symbol
  - Use `ON CONFLICT (symbol, date) DO UPDATE` to handle duplicates
  - Batch insert for efficiency
  - Accept list of dicts with keys: date, open, high, low, close, volume

- `get_price_data_date_range(symbol: str) -> tuple[date | None, date | None]`
  - Return (earliest_date, latest_date) for a symbol
  - Return (None, None) if no data exists
  - Used to determine what data needs to be fetched

- `get_all_symbols_with_price_data() -> list[str]`
  - Return list of all symbols that have price data stored
  - Used for reporting/monitoring

### 2. Enhanced StockDataService (`services/StockDataService.py`)

**Configuration:**

Add environment variable:
- `PRICE_HISTORY_YEARS` - Number of years of price history to maintain (default: 3)

**Updated Function:**

- `fetch_price_history(symbol: str | list | tuple, use_cache: bool = True) -> dict`
  - Add `use_cache` parameter (default True)
  - If `use_cache=False`, fetch directly from yfinance (existing behavior)
  - If `use_cache=True`:
    1. Check database for existing data using `db.get_price_data_date_range()`
    2. Calculate required date range (today - PRICE_HISTORY_YEARS years)
    3. Determine if data is complete and up-to-date
    4. If incomplete: fetch missing data from yfinance and save to DB
    5. If complete: return data from database
    6. If partially complete: fetch only the missing date ranges
  - Return pandas DataFrame in same format as current implementation
  - Log cache hits/misses for monitoring

**New Functions:**

- `update_price_data(symbol: str) -> dict`
  - Update price data for a single symbol
  - Fetch only new data since last stored date
  - Save to database
  - Return status dict: `{symbol, records_added, date_range, status}`

- `is_price_data_stale(symbol: str) -> bool`
  - Check if latest price data is older than 1 business day
  - Account for weekends and holidays
  - Used to determine if update is needed

- `backfill_price_data(symbol: str, years: int = None) -> dict`
  - Fetch full history for a symbol (ignoring existing data)
  - Use provided years or fall back to PRICE_HISTORY_YEARS
  - Save to database
  - Used for initial data population or recovery

### 3. Nightly Update Service (`services/PriceDataService.py`)

**New Service Module:**

Create a new service to handle scheduled price data updates.

**Functions:**

- `update_all_watchlist_prices() -> dict`
  - Get all symbols from `db.get_watch_list()`
  - For each symbol:
    - Check if data is stale using `StockDataService.is_price_data_stale()`
    - If stale or missing: call `StockDataService.update_price_data()`
    - Handle errors gracefully (log and continue to next symbol)
  - Return summary dict with counts, errors, timing
  - Log results for monitoring

- `start()`
  - Infinite loop that runs `update_all_watchlist_prices()` on a schedule
  - Parse `PRICE_UPDATE_HOURS` environment variable (comma-separated HH:MM times)
  - Calculate next scheduled run time based on current time and configured times
  - Example: If times are "02:00,14:00" and current time is 10:00, next run is 14:00 today
  - Example: If times are "02:00,14:00" and current time is 15:00, next run is 02:00 tomorrow
  - Sleep until next scheduled run
  - Should be robust to exceptions (catch, log, continue)

**Environment Variables:**

- `PRICE_UPDATE_HOURS` - Comma-separated list of times (24-hour format HH:MM) to run updates (default: "02:00")
  - Examples: "02:00" (2 AM only), "02:00,14:00" (2 AM and 2 PM), "06:00,12:00,18:00" (6 AM, noon, 6 PM)
  - Service will calculate next scheduled run based on current time and configured times
- `ENABLE_PRICE_UPDATES` - Boolean to enable/disable scheduled updates (default: true)

### 4. Integration into Main Application (`app.py`)

**Changes:**

- Import the new `PriceDataService`
- Add fourth concurrent service to the ThreadPoolExecutor:
  ```python
  ("price_updates", executor.submit(PriceDataService.start))
  ```
- Add conditional execution based on `ENABLE_PRICE_UPDATES` environment variable
- Update logging to include price update service status

### 5. API Endpoint Updates (`api/api.py`)

**Minimal Changes:**

The existing endpoint should work with minimal changes:
```python
@app.route("/api/price-history/<symbol>", methods=["GET"])
def get_price_history(symbol: str):
    # Change this line:
    price_history = StockDataService.fetch_price_history(symbol.upper())
    # To:
    price_history = StockDataService.fetch_price_history(symbol.upper(), use_cache=True)
    # Rest remains the same
```

**Optional Enhancement:**

Add query parameter to force fresh data:
```python
use_cache = request.args.get('cache', 'true').lower() == 'true'
price_history = StockDataService.fetch_price_history(symbol.upper(), use_cache=use_cache)
```

### 6. UI/Visualization Updates (`ui/PriceNewsPlot.py`)

**Changes:**

Update the `plot_with_news()` function to use cached data:
```python
def plot_with_news(symbol: str, use_cache: bool = True):
    price_history = StockDataService.fetch_price_history(symbol, use_cache=use_cache)[symbol.upper()]
    # Rest remains the same
```

## Implementation Phases

### Phase 1: Database Layer (Core Infrastructure)

1. Verify/create `daily_price_history` table schema
2. Implement database functions in `db.py`:
   - `get_price_history()`
   - `save_price_data()`
   - `get_price_data_date_range()`
   - `get_all_symbols_with_price_data()`
3. Write unit tests for database functions

**Testing:** Manually test CRUD operations with sample data

### Phase 2: Enhanced StockDataService (Caching Logic)

1. Add `PRICE_HISTORY_YEARS` environment variable
2. Implement smart caching in `fetch_price_history()`:
   - Check database first
   - Determine missing date ranges
   - Fetch only what's needed from yfinance
   - Save to database
3. Implement helper functions:
   - `update_price_data()`
   - `is_price_data_stale()`
   - `backfill_price_data()`
4. Add comprehensive logging

**Testing:**
- Test with empty database (should fetch from yfinance)
- Test with complete data (should use cache)
- Test with partial data (should fetch gaps)
- Test with stale data (should update)

### Phase 3: Nightly Update Service

1. Create `services/PriceDataService.py`
2. Implement `update_all_watchlist_prices()`
3. Implement scheduled `start()` loop
4. Add environment variables for configuration
5. Add detailed logging and error handling

**Testing:**
- Test with sample watchlist
- Test error handling (invalid symbols, API failures)
- Test scheduling logic (calculate next run time correctly)

### Phase 4: Integration

1. Update `app.py` to start PriceDataService
2. Update API endpoint in `api/api.py` to use cache by default
3. Update UI plotting function to use cache
4. Update CLAUDE.md documentation
5. Update `.env.example` (if it exists) with new variables

**Testing:**
- Run full application with all services
- Verify price data is being updated nightly
- Verify API returns cached data
- Verify frontend still works correctly

### Phase 5: Initial Data Population (Optional)

Create utility script `_utilities/backfill_prices.py`:
- Read all symbols from watchlist
- Call `StockDataService.backfill_price_data()` for each
- Display progress and summary
- Run once to populate initial data

## Data Flow Diagrams

### Current Flow (Without Caching)
```
Frontend → API → StockDataService → yfinance → Frontend
                                    (always)
```

### New Flow (With Caching)
```
Frontend → API → StockDataService → Check DB
                                   ├─ Complete? → Return from DB
                                   ├─ Partial?  → Fetch gaps from yfinance → Save to DB → Return
                                   └─ Missing?  → Fetch all from yfinance → Save to DB → Return

Overnight: PriceDataService → StockDataService → Check stale → Fetch updates → Save to DB
```

## Edge Cases & Considerations

### 1. Market Holidays & Weekends
- yfinance returns no data for non-trading days
- Don't treat this as an error
- Latest data being 1-3 days old on Monday morning is normal

### 2. Stock Splits & Dividends
- yfinance provides adjusted prices by default (`auto_adjust=True`)
- Historical data may change when adjustments occur
- Consider periodic full refresh (e.g., monthly backfill)
- Or: store raw and adjusted prices separately

### 3. Symbol Changes & Delistings
- Symbol may become invalid
- Handle yfinance errors gracefully
- Log warning but continue processing other symbols
- Consider marking symbol as inactive in watchlist

### 4. Database Constraints
- Primary key on (symbol, date) prevents duplicates
- Consider adding index on symbol for faster queries
- Consider partitioning by date if table grows large

### 5. Time Zones
- Market data is in market time (EST/EDT for US)
- Store dates consistently (UTC or market time)
- Document timezone handling clearly

### 6. Concurrent Access
- Multiple threads may try to update same symbol
- Use database transactions and ON CONFLICT to handle safely
- Consider adding application-level locking for nightly updates

### 7. API Rate Limits
- yfinance uses Yahoo Finance API which has rate limits
- Add delays between requests in nightly update (e.g., 0.5-1 second)
- Batch requests where possible (yfinance supports multiple symbols)

## Configuration Summary

New environment variables to add to `.env`:

```bash
# Price Data Configuration
PRICE_HISTORY_YEARS=3              # Years of historical data to maintain
PRICE_UPDATE_HOURS=02:00           # Comma-separated times in HH:MM format (e.g., "02:00,14:00")
ENABLE_PRICE_UPDATES=true          # Enable/disable scheduled updates
```

## Success Criteria

1. ✅ Price data is stored in database for all watchlist symbols
2. ✅ API response time improves (cache hits are faster than yfinance calls)
3. ✅ Nightly job runs successfully and updates all symbols
4. ✅ Frontend continues to work without modifications
5. ✅ System handles missing data gracefully (auto-fetch from yfinance)
6. ✅ System handles stale data (auto-update from yfinance)
7. ✅ Logs provide clear visibility into cache hits/misses and updates
8. ✅ No breaking changes to existing API or UI

## Rollback Plan

If issues arise:
1. Set `ENABLE_PRICE_UPDATES=false` to disable nightly service
2. API can fall back to direct yfinance calls with `use_cache=False`
3. Database changes are additive (no destructive migrations)
4. Can revert code changes to previous commit

## Future Enhancements (Out of Scope)

- Real-time price updates during market hours
- Support for intraday data (minute/hour intervals)
- Data quality monitoring and alerts
- Automatic cleanup of old data beyond retention period
- Export price data to CSV/Excel
- Admin UI to trigger manual updates or backfills
- Metrics dashboard showing cache hit rates, update status, data freshness
