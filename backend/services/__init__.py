import logging
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

from services import db, MonitoringService, NewsAnalysisService, StockDataService, PriceDataService
