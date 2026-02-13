"""Service for scheduled price data updates."""
import datetime
import logging
import os
import time

from services import db, StockDataService

logger = logging.getLogger(__name__)

def _parse_update_hours():
    """Parse PRICE_UPDATE_HOURS environment variable.

    Returns:
        list of (hour, minute) tuples
    """
    hours_str = os.getenv("PRICE_UPDATE_HOURS", "02:00")
    times = []

    for time_str in hours_str.split(","):
        time_str = time_str.strip()
        try:
            parts = time_str.split(":")
            if len(parts) != 2:
                raise ValueError(f"Invalid time format: {time_str}")
            hour = int(parts[0])
            minute = int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError(f"Invalid hour/minute: {time_str}")
            times.append((hour, minute))
        except Exception as e:
            logger.error(f"Error parsing PRICE_UPDATE_HOURS '{time_str}': {e}")
            logger.warning("Using default time 02:00")
            return [(2, 0)]

    if not times:
        logger.warning("No valid times in PRICE_UPDATE_HOURS, using default 02:00")
        return [(2, 0)]

    times.sort()  # Sort chronologically
    return times

def _calculate_next_run_time(update_times: list[tuple[int, int]]) -> datetime.datetime:
    """Calculate the next scheduled run time.

    Args:
        update_times: List of (hour, minute) tuples in sorted order

    Returns:
        datetime of next run
    """
    now = datetime.datetime.now()
    today = now.date()

    # Check each scheduled time today
    for hour, minute in update_times:
        run_time = datetime.datetime.combine(today, datetime.time(hour, minute))
        if run_time > now:
            return run_time

    # All times today have passed, use first time tomorrow
    tomorrow = today + datetime.timedelta(days=1)
    hour, minute = update_times[0]
    return datetime.datetime.combine(tomorrow, datetime.time(hour, minute))

def update_all_watchlist_prices() -> dict:
    """Update price data for all symbols in the watchlist.

    Returns:
        dict with summary: {
            success_count, error_count, skipped_count,
            total_records_added, errors, elapsed_time
        }
    """
    start_time = time.time()
    logger.info("Starting price data update for all watchlist symbols")

    watchlist = db.get_watch_list()
    logger.info(f"Found {len(watchlist)} symbols in watchlist")

    success_count = 0
    error_count = 0
    skipped_count = 0
    total_records_added = 0
    errors = []

    for symbol in watchlist:
        try:
            # Check if update is needed
            if not StockDataService.is_price_data_stale(symbol):
                logger.debug(f"Price data for {symbol} is up-to-date, skipping")
                skipped_count += 1
                continue

            # Update the data
            logger.info(f"Updating price data for {symbol}")
            result = StockDataService.update_price_data(symbol)

            if result['status'] == 'success':
                success_count += 1
                total_records_added += result['records_added']
                logger.info(f"Successfully updated {symbol}: {result['date_range']}")
            else:
                error_count += 1
                error_msg = f"{symbol}: {result.get('message', 'Unknown error')}"
                errors.append(error_msg)
                logger.error(f"Failed to update {symbol}: {result.get('message')}")

            # Add a small delay to avoid rate limiting
            time.sleep(0.5)

        except Exception as e:
            error_count += 1
            error_msg = f"{symbol}: {type(e).__name__}: {e}"
            errors.append(error_msg)
            logger.error(f"Unexpected error updating {symbol}: {e}")

    elapsed_time = time.time() - start_time

    summary = {
        'success_count': success_count,
        'error_count': error_count,
        'skipped_count': skipped_count,
        'total_symbols': len(watchlist),
        'total_records_added': total_records_added,
        'errors': errors,
        'elapsed_time': elapsed_time,
    }

    # Log summary
    log_message = (
        f"Price data update completed in {elapsed_time:.1f}s\n"
        f"  Total symbols: {len(watchlist)}\n"
        f"  Success: {success_count}\n"
        f"  Skipped (up-to-date): {skipped_count}\n"
        f"  Errors: {error_count}\n"
        f"  Records added: {total_records_added}"
    )

    if errors:
        log_message += "\n  Errors:\n"
        for error in errors[:10]:  # Limit to first 10 errors
            log_message += f"    - {error}\n"
        if len(errors) > 10:
            log_message += f"    ... and {len(errors) - 10} more"

    if error_count > 0:
        logger.warning(log_message)
    else:
        logger.info(log_message)

    return summary

def start():
    """Start the price data update service.

    Runs indefinitely, executing updates at configured times.
    """
    logger.info("Starting Price Data Update Service")

    # Check if enabled
    if os.getenv("ENABLE_PRICE_UPDATES", "true").lower() not in ("true", "1", "yes"):
        logger.info("Price data updates are disabled (ENABLE_PRICE_UPDATES=false)")
        logger.info("Service will exit")
        return

    # Parse schedule
    update_times = _parse_update_hours()
    logger.info(f"Scheduled update times: {[f'{h:02d}:{m:02d}' for h, m in update_times]}")

    # Run loop
    while True:
        try:
            # Calculate next run time
            next_run = _calculate_next_run_time(update_times)
            now = datetime.datetime.now()
            wait_seconds = (next_run - now).total_seconds()

            logger.info(
                f"Next price update scheduled for {next_run.strftime('%Y-%m-%d %H:%M:%S')} "
                f"({wait_seconds/3600:.1f} hours from now)"
            )

            # Sleep until next run
            time.sleep(wait_seconds)

            # Run the update
            logger.info("=" * 70)
            logger.info("Starting scheduled price data update")
            logger.info("=" * 70)

            summary = update_all_watchlist_prices()

            logger.info("=" * 70)
            logger.info("Scheduled price data update completed")
            logger.info("=" * 70)

        except KeyboardInterrupt:
            logger.info("Price Data Update Service stopped by user")
            break
        except Exception as e:
            logger.error(f"Error in price data update service: {e}")
            logger.error("Service will retry in 5 minutes")
            time.sleep(300)  # Wait 5 minutes before retrying
