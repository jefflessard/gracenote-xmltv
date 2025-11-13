#!/usr/bin/env python3
"""
api_client.py: Gracenote API client with async, retry, and concurrency control
Handles all HTTP requests to Gracenote OnConnect APIs with resilience
"""

import asyncio
import logging
from typing import List, Dict, Any
import aiohttp
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log
)

logger = logging.getLogger(__name__)

BASE_URL = "http://data.tmsapi.com/v1.1"


class APIError(Exception):
    """Base API error"""
    pass


class APIAuthenticationError(APIError):
    """Authentication failed (401)"""
    pass


class APINotFoundError(APIError):
    """Resource not found (404)"""
    pass


class RateLimitError(APIError):
    """Rate limited (429)"""
    pass


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type((
        aiohttp.ClientError,
        asyncio.TimeoutError,
        RateLimitError
    )),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True
)
async def fetch_airing(
    session: aiohttp.ClientSession,
    station_id: str,
    api_key: str,
    lineup_id: str,
    start_date: str,
    end_date: str
) -> List[Dict[str, Any]]:
    """
    Fetch airings for a single station with automatic retry.
    
    Args:
        session: aiohttp ClientSession
        station_id: Station ID (e.g., "11331")
        lineup_id: Lineup ID. If not provided, channel numbers will
                   not be included in the response
        api_key: Gracenote API key
        start_date: ISO 8601 start datetime
        end_date: ISO 8601 end datetime
    
    Returns:
        List of airing dictionaries from API response
    
    Raises:
        APIAuthenticationError: Invalid API key
        APINotFoundError: Station not found
        RateLimitError: Rate limited (will retry)
        aiohttp.ClientError: Network error (will retry)
    """
    url = f"{BASE_URL}/stations/{station_id}/airings"
    params = {
        'api_key': api_key,
        'lineupId': lineup_id,
        'startDateTime': start_date,
        'endDateTime': end_date
    }
    
    async with session.get(url, params=params, timeout=30) as resp:
        if resp.status == 401:
            raise APIAuthenticationError("Invalid API key")
        elif resp.status == 404:
            raise APINotFoundError(f"Station {station_id} not found")
        elif resp.status == 429:
            retry_after = int(resp.headers.get('Retry-After', '60'))
            logger.warning(f"Rate limited. Waiting {retry_after}s before retry")
            await asyncio.sleep(retry_after)
            raise RateLimitError("Rate limited by API")
        elif resp.status >= 500:
            raise aiohttp.ClientError(f"Server error: {resp.status}")
        
        resp.raise_for_status()
        return await resp.json()

async def fetch_all_airings(
    station_ids: List[tuple[str, str]],
    api_key: str,
    start_date: str,
    end_date: str,
    max_concurrent: int = 5
) -> List[Dict[str, Any]]:
    """
    Fetch airings for multiple stations concurrently with bounded concurrency.
    
    Args:
        station_ids: List of station IDs and lineup IDs
        api_key: Gracenote API key
        start_date: ISO 8601 start datetime
        end_date: ISO 8601 end datetime
        max_concurrent: Maximum concurrent requests (default: 5)
    
    Returns:
        Aggregated list of all airings
    """
    async with aiohttp.ClientSession() as session:
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def bounded_fetch(station_id: str, lineup_id: str) -> List[Dict[str, Any]]:
            """Fetch with semaphore to limit concurrency"""
            async with semaphore:
                try:
                    return await fetch_airing(
                        session, station_id, api_key, lineup_id, start_date, end_date
                    )
                except APINotFoundError as e:
                    logger.warning(f"Skipping station {station_id}: {e}")
                    return []
                except Exception as e:
                    logger.warning(f"Failed to fetch station {station_id}: {e}")
                    return []
        
        tasks = [bounded_fetch(sid, lid) for sid, lid in station_ids]
        results = await asyncio.gather(*tasks)
        
        # Flatten results
        airings = []
        for result in results:
            airings.extend(result)

        return airings


async def fetch_lineups(
    session: aiohttp.ClientSession,
    country: str,
    postal_code: str,
    api_key: str
) -> List[Dict[str, Any]]:
    """
    Fetch available lineups for a country and postal code.
    
    Args:
        session: aiohttp ClientSession
        country: Country code (e.g., "USA")
        postal_code: Postal code
        api_key: Gracenote API key
    
    Returns:
        List of lineup dictionaries
    """
    url = f"{BASE_URL}/lineups"
    params = {
        'country': country,
        'postalCode': postal_code,
        'api_key': api_key
    }
    
    async with session.get(url, params=params, timeout=30) as resp:
        if resp.status == 401:
            raise APIAuthenticationError("Invalid API key")
        elif resp.status == 404:
            raise APINotFoundError(f"No lineups found for {country} {postal_code}")
        
        resp.raise_for_status()
        return await resp.json()


async def fetch_channels(
    session: aiohttp.ClientSession,
    lineup_id: str,
    api_key: str
) -> List[Dict[str, Any]]:
    """
    Fetch available channels for a lineup.
    
    Args:
        session: aiohttp ClientSession
        lineup_id: Lineup ID
        api_key: Gracenote API key
    
    Returns:
        List of channel/station dictionaries
    """
    url = f"{BASE_URL}/lineups/{lineup_id}/channels"
    params = {'api_key': api_key}
    
    async with session.get(url, params=params, timeout=30) as resp:
        if resp.status == 401:
            raise APIAuthenticationError("Invalid API key")
        elif resp.status == 404:
            raise APINotFoundError(f"Lineup {lineup_id} not found")
        
        resp.raise_for_status()
        return await resp.json()


def get_all_airings(
    station_ids: List[str],
    api_key: str,
    start_date: str,
    end_date: str
) -> List[Dict[str, Any]]:
    """
    Synchronous wrapper for fetch_all_airings (hides async complexity).
    
    Args:
        station_ids: List of station IDs
        api_key: Gracenote API key
        start_date: ISO 8601 start datetime
        end_date: ISO 8601 end datetime
    
    Returns:
        Aggregated list of all airings
    """
    return asyncio.run(
        fetch_all_airings(station_ids, api_key, start_date, end_date)
    )


async def get_lineups_async(
    country: str,
    postal_code: str,
    api_key: str
) -> List[Dict[str, Any]]:
    """Async wrapper for fetch_lineups"""
    async with aiohttp.ClientSession() as session:
        return await fetch_lineups(session, country, postal_code, api_key)


async def get_channels_async(
    lineup_id: str,
    api_key: str
) -> List[Dict[str, Any]]:
    """Async wrapper for fetch_channels"""
    async with aiohttp.ClientSession() as session:
        return await fetch_channels(session, lineup_id, api_key)


def get_lineups(country: str, postal_code: str, api_key: str) -> List[Dict[str, Any]]:
    """Synchronous wrapper for get_lineups_async"""
    return asyncio.run(get_lineups_async(country, postal_code, api_key))


def get_channels(lineup_id: str, api_key: str) -> List[Dict[str, Any]]:
    """Synchronous wrapper for get_channels_async"""
    return asyncio.run(get_channels_async(lineup_id, api_key))
