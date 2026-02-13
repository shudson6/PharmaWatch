import logging

from flask import Flask, request

from services import db, StockDataService

logger = logging.getLogger(__name__)

app = Flask(__name__)

@app.route("/api/articles/<symbol>", methods=["GET"])
def get_articles(symbol: str):
    """API endpoint to get articles for a given stock symbol.

    Args:
        symbol (str): Stock symbol to retrieve articles for.
    """
    logger.info(f"Received request for articles for symbol: {symbol}")
    titles = db.get_titles_for_symbol(symbol.upper())
    articles = [
        db.get_article_with_summary(symbol.upper(), title)
        for title, _ in titles
    ]
    logger.info(f"Returning {len(articles)} articles for symbol: {symbol}")
    return articles

@app.route("/api/price-history/<symbol>", methods=["GET"])
def get_price_history(symbol: str):
    """API endpoint to get price history for a given stock symbol.

    Args:
        symbol (str): Stock symbol to retrieve price history for.

    Query parameters:
        cache (str): "true" (default) to use cache, "false" to fetch fresh from yfinance
    """
    logger.info(f"Received request for price history for symbol: {symbol}")

    # Check cache parameter
    use_cache = request.args.get('cache', 'true').lower() in ('true', '1', 'yes')

    price_history = StockDataService.fetch_price_history(symbol.upper(), use_cache=use_cache)
    df = price_history[symbol.upper()].reset_index()
    df['Date'] = df['Date'].dt.strftime('%Y-%m-%d')
    logger.info(f"Returning {len(df)} price history records for symbol: {symbol}")
    return df.to_dict(orient="records")