"""Collection of functions to write to and read from the database."""
import datetime
import os

import psycopg2

def get_connection_info() -> dict:
    return {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "database": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
    }

def get_connection() -> psycopg2.extensions.connection:
    return psycopg2.connect(**get_connection_info())

def get_article(id_or_symbol: (str | int), title: str=None):
    """Retrieve a news article from the database.

    Args:
        id_or_symbol (str, optional): the article ID or symbol. if title is provided,
        this is the symbol, otherwise it is assumed to be the article ID.
        title (str, optional): the title of the article

    Returns:
        dict: article data, or None if not found
    """
    conn = get_connection()
    cursor = conn.cursor()
    if title is None:
        cursor.execute("""
            SELECT id, symbol, date, title, content_type, content, url, retrieved_ts
            FROM investing.press_release
            WHERE id = %s;
        """, (id_or_symbol,))
    else:
        cursor.execute("""
            SELECT id, symbol, date, title, content_type, content, url, retrieved_ts
            FROM investing.press_release
            WHERE symbol = %s AND title = %s;
        """, (id_or_symbol, title))
    row = cursor.fetchone()
    cursor.close()
    if row:
        return {
            "pr_id": row[0],
            "symbol": row[1],
            "date": row[2],
            "title": row[3],
            "content_type": row[4],
            "content": row[5],
            "document_url": row[6],
            "retrieved_ts": row[7],
        }
    return None

def get_article_with_summary(id_or_symbol: (str | int), title: str=None):
    """Retrieve a news article and its summary from the database.

    Args:
        id_or_symbol (str, optional): the article ID or symbol. if title is provided,
        this is the symbol, otherwise it is assumed to be the article ID.
        title (str, optional): the title of the article

    Returns:
        dict: article data with summary, or None if not found
    """
    conn = get_connection()
    cursor = conn.cursor()
    if title is None:
        cursor.execute("""
            SELECT pr.id, pr.symbol, pr.date, pr.title, pr.content_type,
                   pr.content, pr.url, pr.retrieved_ts,
                   ps.id, ps.category, ps.sentiment, ps.summary,
                   ps.timestamp, ps.model_used, ps.prompt
            FROM investing.press_release pr
            LEFT JOIN investing.pr_summary ps ON pr.id = ps.pr_id
            WHERE pr.id = %s;
            ORDER BY ps.timestamp DESC LIMIT 1;
        """, (id_or_symbol,))
    else:
        cursor.execute("""
            SELECT pr.id, pr.symbol, pr.date, pr.title, pr.content_type,
                   pr.content, pr.url, pr.retrieved_ts,
                   ps.id, ps.category, ps.sentiment, ps.summary,
                   ps.timestamp, ps.model_used, ps.prompt
            FROM investing.press_release pr
            LEFT JOIN investing.pr_summary ps ON pr.id = ps.pr_id
            WHERE pr.symbol = %s AND pr.title = %s
            ORDER BY ps.timestamp DESC LIMIT 1;
        """, (id_or_symbol, title))
    row = cursor.fetchone()
    cursor.close()
    if row:
        return {
            "pr_id": row[0],
            "symbol": row[1],
            "date": row[2],
            "title": row[3],
            "content_type": row[4],
            "content": row[5],
            "document_url": row[6],
            "retrieved_ts": row[7],
            "summary_id": row[8],
            "category": row[9],
            "sentiment": row[10],
            "summary": row[11],
            "timestamp": row[12],
            "model_used": row[13],
            "prompt": row[14],
        }
    return None

def get_titles_for_symbol(symbol: str):
    """Get a list of (title, date) tuples for the given symbol."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT title, date
        FROM investing.press_release
        WHERE symbol = %s;
    """, (symbol,))
    titles = [(row[0], row[1]) for row in cursor.fetchall()]
    cursor.close()
    return titles

def get_unsummarized_articles():
    """Get a list of articles that do not yet have summaries."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT pr.id, pr.symbol, pr.date, pr.title, pr.content_type,
               pr.content, pr.url, pr.retrieved_ts
        FROM investing.press_release pr
        LEFT JOIN investing.pr_summary ps ON pr.id = ps.pr_id
        WHERE ps.id IS NULL;
    """)
    articles = []
    for row in cursor.fetchall():
        articles.append({
            "pr_id": row[0],
            "symbol": row[1],
            "date": row[2],
            "title": row[3],
            "content_type": row[4],
            "content": row[5],
            "document_url": row[6],
            "retrieved_ts": row[7],
        })
    cursor.close()
    return articles

def get_watch_list():
    """Get the list of symbols being actively monitored."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT symbol FROM investing.watchlist
        WHERE active;
    """)
    watchlist = [row[0] for row in cursor.fetchall()]
    cursor.close()
    return watchlist

def save_new_article(symbol, date, title, content_type, content, url, retrieved_ts):
    """Save an article to the database. Return the new article's ID.

    Args:
        symbol (str): the associated stock symbol
        date (datetime.date or str): the publication date of the article
        title (str): the title of the article
        content_type (str): the MIME type of the content being stored
        content (str): the content of the article
        url (str): the URL where the article was retrieved
        retrieved_ts (datetime): datetime when the article was retrieved

    Returns:
        str: ID of the new article record
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO investing.press_release
        (symbol, date, title, content_type, content, url, retrieved_ts)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id;
    """, (symbol, date, title, content_type, content, url, retrieved_ts))
    pr_id = cursor.fetchone()[0]
    conn.commit()
    cursor.close()
    return pr_id

def save_new_article_summary(pr_id, category, sentiment, summary, timestamp, model, prompt):
    """Save a summary for an article to the database.

    Args:
        pr_id (str): ID of the article being summarized
        summary (str): the summary text
        timestamp (datetime): when the summary was created
        model (str): name of the model used to summarize the article
        prompt (json): the prompt used to generate the summary, preferably not
            including the article content (use a placeholder instead)

    Returns:
        str: ID of the new summary record
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO investing.pr_summary
        (pr_id, category, sentiment, summary, timestamp, model_used, prompt)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id;
    """, (pr_id, category, sentiment, summary, timestamp, model, prompt))
    summary_id = cursor.fetchone()[0]
    conn.commit()
    cursor.close()
    return summary_id

# ============================================================================
# Price History Functions
# ============================================================================

def get_price_history(symbol: str, start_date: datetime.date = None,
                     end_date: datetime.date = None) -> list[dict]:
    """Retrieve price history for a symbol from the database.

    Args:
        symbol (str): Stock symbol
        start_date (date, optional): Start date for range query
        end_date (date, optional): End date for range query

    Returns:
        list[dict]: List of price records with keys: date, open, high, low, close, volume
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Build query based on date parameters
    if start_date and end_date:
        cursor.execute("""
            SELECT date, open, high, low, close, volume
            FROM investing.daily_price_history
            WHERE symbol = %s AND date >= %s AND date <= %s
            ORDER BY date ASC;
        """, (symbol.upper().ljust(6), start_date, end_date))
    elif start_date:
        cursor.execute("""
            SELECT date, open, high, low, close, volume
            FROM investing.daily_price_history
            WHERE symbol = %s AND date >= %s
            ORDER BY date ASC;
        """, (symbol.upper().ljust(6), start_date))
    elif end_date:
        cursor.execute("""
            SELECT date, open, high, low, close, volume
            FROM investing.daily_price_history
            WHERE symbol = %s AND date <= %s
            ORDER BY date ASC;
        """, (symbol.upper().ljust(6), end_date))
    else:
        cursor.execute("""
            SELECT date, open, high, low, close, volume
            FROM investing.daily_price_history
            WHERE symbol = %s
            ORDER BY date ASC;
        """, (symbol.upper().ljust(6),))

    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    return [
        {
            "date": row[0],
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": int(row[5]),
        }
        for row in rows
    ]

def save_price_data(symbol: str, price_data: list[dict]) -> int:
    """Save or update price data for a symbol.

    Uses ON CONFLICT to handle duplicates - will update existing records.

    Args:
        symbol (str): Stock symbol
        price_data (list[dict]): List of dicts with keys: date, open, high, low, close, volume

    Returns:
        int: Number of records inserted or updated
    """
    if not price_data:
        return 0

    conn = get_connection()
    cursor = conn.cursor()

    # Prepare data for batch insert
    # Symbol needs to be padded to 6 characters for CHAR(6) type
    padded_symbol = symbol.upper().ljust(6)
    values = [
        (padded_symbol, item['date'], item['open'], item['high'],
         item['low'], item['close'], item['volume'])
        for item in price_data
    ]

    # Use execute_batch for better performance with many records
    from psycopg2.extras import execute_batch

    execute_batch(cursor, """
        INSERT INTO investing.daily_price_history
        (symbol, date, open, high, low, close, volume)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (symbol, date)
        DO UPDATE SET
            open = EXCLUDED.open,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            close = EXCLUDED.close,
            volume = EXCLUDED.volume;
    """, values)

    rows_affected = cursor.rowcount
    conn.commit()
    cursor.close()
    conn.close()

    return rows_affected

def get_price_data_date_range(symbol: str) -> tuple[datetime.date | None, datetime.date | None]:
    """Get the earliest and latest dates of stored price data for a symbol.

    Args:
        symbol (str): Stock symbol

    Returns:
        tuple: (earliest_date, latest_date) or (None, None) if no data exists
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT MIN(date), MAX(date)
        FROM investing.daily_price_history
        WHERE symbol = %s;
    """, (symbol.upper().ljust(6),))

    row = cursor.fetchone()
    cursor.close()
    conn.close()

    if row and row[0] is not None:
        return (row[0], row[1])
    return (None, None)

def get_all_symbols_with_price_data() -> list[str]:
    """Get list of all symbols that have price data stored.

    Returns:
        list[str]: List of stock symbols
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT DISTINCT symbol
        FROM investing.daily_price_history
        ORDER BY symbol;
    """)

    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    # Strip padding from CHAR(6) type
    return [row[0].strip() for row in rows]
