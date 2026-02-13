import datetime
import logging
import os

import pandas as pd
import yfinance as yf

from services import db

logger = logging.getLogger(__name__)

def _get_price_history_years():
    """Get configured number of years of price history to maintain."""
    return int(os.getenv("PRICE_HISTORY_YEARS", "3"))

def _get_required_date_range():
    """Calculate the required date range for price history."""
    end_date = datetime.date.today()
    years = _get_price_history_years()
    start_date = end_date - datetime.timedelta(days=years * 365)
    return start_date, end_date

def fetch_price_history(symbol: (str | list | tuple), use_cache: bool = True):
    """Fetch price history for symbol(s), using database cache if enabled.

    Args:
        symbol: Stock symbol(s) to fetch
        use_cache: If True, check database cache first. If False, always fetch from yfinance.

    Returns:
        pandas DataFrame with price data in yfinance format
    """
    # Handle list/tuple of symbols
    if isinstance(symbol, (list, tuple)):
        return _fetch_multiple_symbols(symbol, use_cache)

    # Single symbol case
    symbol = symbol.upper()

    if not use_cache:
        logger.info(f"Fetching price history for {symbol} from yfinance (cache disabled)")
        return _fetch_from_yfinance(symbol)

    # Check cache
    logger.debug(f"Checking database cache for {symbol}")
    required_start, required_end = _get_required_date_range()
    cached_start, cached_end = db.get_price_data_date_range(symbol)

    if cached_start is None:
        # No cached data - fetch all from yfinance
        logger.info(f"No cached data for {symbol}, fetching from yfinance")
        df = _fetch_from_yfinance(symbol)
        _save_dataframe_to_db(symbol, df)
        return df

    # Check if cache is complete and up-to-date
    cache_is_complete = (cached_start <= required_start and
                        cached_end >= required_end - datetime.timedelta(days=3))

    if cache_is_complete:
        # Return from cache
        logger.info(f"Using cached data for {symbol} ({cached_start} to {cached_end})")
        return _load_from_db(symbol, required_start, required_end)

    # Cache is partial - fetch missing data
    logger.info(f"Cached data for {symbol} is incomplete, fetching updates")
    df = _fetch_from_yfinance(symbol)
    _save_dataframe_to_db(symbol, df)
    return df

def _fetch_multiple_symbols(symbols: (list | tuple), use_cache: bool):
    """Fetch price history for multiple symbols."""
    # For now, fetch individually and combine
    # Could be optimized to use yfinance batch download in future
    result = {}
    for symbol in symbols:
        try:
            result[symbol.upper()] = fetch_price_history(symbol, use_cache)[symbol.upper()]
        except Exception as e:
            logger.error(f"Failed to fetch data for {symbol}: {e}")

    # Combine into multi-level columns like yfinance does
    if len(result) > 1:
        return pd.concat(result, axis=1)
    elif len(result) == 1:
        symbol = list(result.keys())[0]
        return pd.DataFrame({symbol: result[symbol]})
    else:
        return pd.DataFrame()

def _fetch_from_yfinance(symbol: str):
    """Fetch price data from yfinance."""
    years = _get_price_history_years()
    logger.info(f"Fetching {years}y price history for {symbol} from yfinance")
    data = yf.download(symbol, period=f"{years}y", group_by="ticker",
                      interval="1d", auto_adjust=True, progress=False)
    logger.info(f"Fetched {len(data)} days of price data for {symbol}")

    # yfinance returns multi-level columns for single symbol, normalize it
    if symbol in data.columns.levels[0] if hasattr(data.columns, 'levels') else []:
        # Multi-level, extract the symbol level
        data = data[symbol]

    # Wrap in dict for consistency
    return {symbol: data}

def _load_from_db(symbol: str, start_date: datetime.date, end_date: datetime.date):
    """Load price history from database and convert to yfinance format."""
    records = db.get_price_history(symbol, start_date, end_date)

    if not records:
        return {symbol: pd.DataFrame()}

    # Convert to DataFrame
    df = pd.DataFrame(records)
    df['Date'] = pd.to_datetime(df['date'])
    df = df.set_index('Date')
    df = df[['open', 'high', 'low', 'close', 'volume']]
    df.columns = ['Open', 'High', 'Low', 'Close', 'Volume']

    return {symbol: df}

def _save_dataframe_to_db(symbol: str, df_dict: dict):
    """Save yfinance DataFrame to database."""
    if symbol not in df_dict:
        logger.warning(f"No data for {symbol} in DataFrame")
        return

    df = df_dict[symbol]

    if df.empty:
        logger.warning(f"Empty DataFrame for {symbol}, nothing to save")
        return

    # Convert DataFrame to list of dicts
    records = []
    for date, row in df.iterrows():
        records.append({
            'date': date.date() if hasattr(date, 'date') else date,
            'open': float(row['Open']),
            'high': float(row['High']),
            'low': float(row['Low']),
            'close': float(row['Close']),
            'volume': int(row['Volume']),
        })

    rows_saved = db.save_price_data(symbol, records)
    logger.info(f"Saved {rows_saved} price records for {symbol} to database")

def update_price_data(symbol: str) -> dict:
    """Update price data for a single symbol.

    Fetches only new data since the last stored date.

    Args:
        symbol: Stock symbol to update

    Returns:
        dict with status: {symbol, records_added, date_range, status}
    """
    symbol = symbol.upper()
    logger.info(f"Updating price data for {symbol}")

    try:
        # Get current data range
        cached_start, cached_end = db.get_price_data_date_range(symbol)

        # Fetch fresh data
        df_dict = _fetch_from_yfinance(symbol)

        if symbol not in df_dict or df_dict[symbol].empty:
            return {
                'symbol': symbol,
                'status': 'error',
                'message': 'No data returned from yfinance',
                'records_added': 0,
            }

        # Save to database
        _save_dataframe_to_db(symbol, df_dict)

        # Get new range
        new_start, new_end = db.get_price_data_date_range(symbol)

        return {
            'symbol': symbol,
            'status': 'success',
            'records_added': len(df_dict[symbol]),
            'date_range': f"{new_start} to {new_end}",
            'previous_end': cached_end,
            'new_end': new_end,
        }

    except Exception as e:
        logger.error(f"Error updating price data for {symbol}: {e}")
        return {
            'symbol': symbol,
            'status': 'error',
            'message': str(e),
            'records_added': 0,
        }

def is_price_data_stale(symbol: str) -> bool:
    """Check if price data for a symbol needs updating.

    Data is considered stale if the latest date is more than 3 days old
    (accounting for weekends and holidays).

    Args:
        symbol: Stock symbol to check

    Returns:
        bool: True if data is stale or missing, False otherwise
    """
    symbol = symbol.upper()
    cached_start, cached_end = db.get_price_data_date_range(symbol)

    if cached_end is None:
        # No data at all
        return True

    # Check if latest data is older than 3 days
    days_old = (datetime.date.today() - cached_end).days
    is_stale = days_old > 3

    if is_stale:
        logger.debug(f"Price data for {symbol} is {days_old} days old (stale)")

    return is_stale

def backfill_price_data(symbol: str, years: int = None) -> dict:
    """Fetch and store full price history for a symbol.

    This ignores existing data and fetches the full history.

    Args:
        symbol: Stock symbol to backfill
        years: Number of years to fetch (default: PRICE_HISTORY_YEARS)

    Returns:
        dict with status: {symbol, records_added, date_range, status}
    """
    symbol = symbol.upper()
    years = years or _get_price_history_years()
    logger.info(f"Backfilling {years}y of price data for {symbol}")

    try:
        df_dict = _fetch_from_yfinance(symbol)

        if symbol not in df_dict or df_dict[symbol].empty:
            return {
                'symbol': symbol,
                'status': 'error',
                'message': 'No data returned from yfinance',
                'records_added': 0,
            }

        _save_dataframe_to_db(symbol, df_dict)

        new_start, new_end = db.get_price_data_date_range(symbol)

        return {
            'symbol': symbol,
            'status': 'success',
            'records_added': len(df_dict[symbol]),
            'date_range': f"{new_start} to {new_end}",
        }

    except Exception as e:
        logger.error(f"Error backfilling price data for {symbol}: {e}")
        return {
            'symbol': symbol,
            'status': 'error',
            'message': str(e),
            'records_added': 0,
        }
