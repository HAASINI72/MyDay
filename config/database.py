import logging
import os

import mysql.connector
from dotenv import load_dotenv
from mysql.connector import Error

load_dotenv()

logger = logging.getLogger(__name__)


def get_db_connection():
    try:
        port = int(os.getenv("DB_PORT", "3306"))
    except ValueError:
        logger.error("Invalid DB_PORT: expected an integer.")
        return None

    try:
        return mysql.connector.connect(
            host=os.getenv("DB_HOST"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME"),
            port=port,
        )
    except Error as error:
        logger.error(
            "MySQL connection failed (errno=%s, SQLSTATE=%s). "
            "Check the database settings and server availability.",
            error.errno,
            error.sqlstate,
        )
        return None
