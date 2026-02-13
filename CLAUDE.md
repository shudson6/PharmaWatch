# CLAUDE.md

## Project Overview

PharmaWatch is a pharmaceutical news monitoring and analysis system that tracks company press releases and correlates them with stock price movements to identify investment opportunities. The system automatically scrapes press releases, analyzes them using a local LLM, and stores the results for visualization and analysis.

## Architecture

### Backend (Python)

The backend is a multi-threaded Python application that runs four concurrent services:

1. **MonitoringService** - Periodically checks company websites for new press releases
2. **NewsAnalysisService** - Processes articles through a local LLM for summarization and sentiment analysis
3. **PriceDataService** - Scheduled updates of stock price data for all watchlist symbols
4. API Service - Flask API for frontend data access (when running separately)

### Frontend (Next.js/TypeScript)

Next.js web application for visualizing press releases, summaries, and stock price correlations.

### Database (PostgreSQL)

Three main tables in the `investing` schema:

- `press_release` - Press release metadata and content (id, symbol, date, title, content_type, content, url, retrieved_ts)
- `pr_summary` - LLM-generated summaries (id, pr_id, category, sentiment, summary, timestamp, model_used, prompt)
- `daily_price_history` - Historical stock prices (symbol, date, open, close, high, low, volume)
- `watchlist` - Symbols to actively monitor (symbol, active)

## Directory Structure

```
PharmaWatch/
├── backend/
│   ├── app.py                      # Main entry point - orchestrates all services
│   ├── monitoring.yaml             # Company-specific scraping configurations
│   ├── compose.yaml               # Docker compose for services
│   ├── requirements.txt           # Python dependencies
│   ├── monitors/
│   │   └── MonitorBase.py         # Base class for web scraping press releases
│   ├── services/
│   │   ├── MonitoringService.py   # Orchestrates monitoring runs
│   │   ├── NewsAnalysisService.py # Queues and processes articles with LLM
│   │   ├── StockDataService.py    # Fetches and caches stock price data
│   │   ├── PriceDataService.py    # Scheduled price data updates
│   │   └── db.py                  # Database access layer
│   ├── api/
│   │   └── api.py                 # Flask REST API endpoints
│   └── ui/
│       └── PriceNewsPlot.py       # Visualization utilities
└── frontend/                      # Next.js web application
```

## Key Components

### MonitorBase (monitors/MonitorBase.py)

Flexible web scraper that uses XPath selectors configured in `monitoring.yaml`. Each company has configuration specifying:
- Press release page URL
- XPath selectors for articles, dates, titles, and PDF links
- Whether direct scraping or article page visits are required

Downloads PDFs and converts them to markdown using `pymupdf4llm`.

### MonitoringService (services/MonitoringService.py)

- Loads configuration from `monitoring.yaml`
- Iterates through active symbols in the watchlist
- Creates MonitorBase instances with company-specific configs
- Saves new articles to the database
- Queues articles for LLM analysis
- Runs on a configurable interval (PASSIVE_WATCH_INTERVAL env var)

### NewsAnalysisService (services/NewsAnalysisService.py)

- Maintains a queue of articles to analyze
- Sends article content to local LLM server (INFERENCE_URL env var)
- Extracts summary, subject category, and sentiment from LLM response
- Saves analysis results to `pr_summary` table
- Can process backlog of unsummarized articles on startup

### StockDataService (services/StockDataService.py)

Intelligent price data caching service:
- `fetch_price_history()` - Get price data with smart caching
  - Checks database cache first
  - Returns cached data if complete and up-to-date
  - Fetches missing data from yfinance only when needed
  - Automatically saves fetched data to database
- `update_price_data()` - Update price data for single symbol
- `is_price_data_stale()` - Check if data needs updating (>3 days old)
- `backfill_price_data()` - Fetch full history for a symbol
- Configurable via PRICE_HISTORY_YEARS environment variable (default: 3)
- Maintains backward compatibility with original yfinance format

### PriceDataService (services/PriceDataService.py)

Scheduled service for automated price data updates:
- `update_all_watchlist_prices()` - Update all watchlist symbols
  - Checks each symbol for staleness
  - Skips symbols with current data
  - Updates stale data with rate limiting (0.5s delay)
  - Returns summary with counts, errors, and timing
- `start()` - Infinite loop for scheduled execution
  - Parses PRICE_UPDATE_HOURS environment variable (HH:MM format)
  - Supports multiple update times per day (e.g., "02:00,14:00")
  - Calculates next run time and sleeps until scheduled
  - Robust error handling with retry logic
- Configurable via ENABLE_PRICE_UPDATES to disable service

### Database Layer (services/db.py)

Functions for data access:

**Press Release Functions:**
- `get_article()` / `get_article_with_summary()` - Retrieve articles
- `get_titles_for_symbol()` - Get all article titles for a symbol
- `get_unsummarized_articles()` - Find articles needing analysis
- `save_new_article()` - Insert new press release
- `save_new_article_summary()` - Insert LLM analysis results

**Price Data Functions:**
- `get_price_history()` - Query price data with optional date ranges
- `save_price_data()` - Insert or update price records (batch upsert)
- `get_price_data_date_range()` - Get earliest and latest dates for symbol
- `get_all_symbols_with_price_data()` - List all symbols with cached data

**Watchlist Functions:**
- `get_watch_list()` - Get active symbols to monitor

### Configuration (monitoring.yaml)

YAML configuration file defining scraping parameters for each company. Each company entry includes:
- `name` - Full company name
- `symbol` - Stock ticker symbol
- `press_releases` - Scraping configuration with XPath selectors

Example structure:
```yaml
company:
  agio:
    name: Agios Pharmaceuticals Inc
    symbol: AGIO
    press_releases:
      url: https://investor.agios.com/news-events/press-releases
      article_xpath: "//article//article"
      date_xpath: ".//*[@class='nir-widget--news--date-time']"
      title_xpath: ".//*[@class='nir-widget--news--headline']"
      pdf_link_text: "View PDF"
```

## Environment Variables

Required configuration (typically in `.env` file):

**Database:**
- `DB_HOST` - PostgreSQL host
- `DB_PORT` - PostgreSQL port
- `DB_NAME` - Database name
- `DB_USER` - Database user
- `DB_PASSWORD` - Database password

**Services:**
- `INFERENCE_URL` - Local LLM server endpoint for summarization
- `PASSIVE_WATCH_INTERVAL` - Seconds between monitoring runs
- `LOG_TO_FILE` - Optional: Enable file logging

**Price Data (New):**
- `PRICE_HISTORY_YEARS` - Years of price data to maintain (default: 3)
- `PRICE_UPDATE_HOURS` - Comma-separated times in HH:MM format (default: "02:00")
  - Examples: "02:00", "02:00,14:00", "06:00,12:00,18:00"
- `ENABLE_PRICE_UPDATES` - Enable/disable scheduled updates (default: true)

## Running the Application

### Backend
```bash
cd backend
python app.py
```

This starts all three services (monitoring, analysis, API) in separate threads.

### Frontend
```bash
cd frontend
npm run dev
```

## Adding New Companies

To monitor a new pharmaceutical company:

1. Add the company to the `watchlist` table in PostgreSQL:
   ```sql
   INSERT INTO investing.watchlist (symbol, active) VALUES ('NEWSYM', true);
   ```

2. Add configuration to `monitoring.yaml`:
   - Inspect the company's press release page
   - Determine XPath selectors for articles, dates, titles, and PDF links
   - Add entry following existing pattern

3. The MonitoringService will automatically pick up the new symbol on the next run

## Development Notes

- Uses `requests` + `lxml` for web scraping (no Selenium/WebDriver required)
- PDF extraction handled by `pymupdf4llm` library
- LLM integration expects JSON responses with `summary`, `subject`, and `sentiment` fields
- Date parsing handled by `dateparser` library for flexibility
- Multi-threaded architecture allows concurrent monitoring and analysis
