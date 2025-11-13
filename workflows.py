#!/usr/bin/env python3
"""
workflows.py: Configure and download workflows
Handles user interaction and orchestrates API calls and conversion
"""

import json
import os
import sys
from datetime import datetime, timedelta
from typing import List, Dict, Any
import api_client
import xmltv_converter


CONFIG_FILE = 'config.json'


def load_config() -> Dict[str, Any]:
    """
    Load configuration from config.json.
    
    Returns:
        Configuration dictionary
    
    Raises:
        FileNotFoundError: If config.json doesn't exist
        json.JSONDecodeError: If config.json is invalid JSON
    """
    if not os.path.exists(CONFIG_FILE):
        raise FileNotFoundError(f"Configuration file not found: {CONFIG_FILE}")
    
    with open(CONFIG_FILE, 'r') as f:
        return json.load(f)


def save_config(config: Dict[str, Any]) -> None:
    """
    Save configuration to config.json.
    
    Args:
        config: Configuration dictionary
    """
    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)
    print(f"Configuration saved to {CONFIG_FILE}")


def configure(reset: bool = False) -> None:
    """
    Interactive configuration workflow.
    Guides user through selecting country, postal code, lineups, and stations.
    
    Args:
        reset: If True, clear existing config and start fresh
    """
    config = {}
    
    # Check for existing config
    if not reset and os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            config = json.load(f)
        print(f"Found existing configuration with {len(config.get('stations', []))} stations")
        overwrite = input("Overwrite existing configuration? (y/n): ").strip().lower()
        if overwrite != 'y':
            print("Keeping existing configuration")
            return
    
    print("\n=== Gracenote XMLTV Configuration ===\n")
    
    # Step 1: API Key
    print("Step 1: Gracenote API Key")
    api_key = input("Enter Gracenote API Key: ").strip()
    if not api_key:
        print("API key required")
        sys.exit(1)
    
    # Step 2: Location
    print("\nStep 2: Location")
    country = input("Country code (default: USA): ").strip() or "USA"
    postal_code = input("Postal code: ").strip()
    if not postal_code:
        print("Postal code required")
        sys.exit(1)
    
    # Step 3: Fetch and select lineups
    print("\nStep 3: Fetching available lineups...")
    try:
        lineups = api_client.get_lineups(country, postal_code, api_key)
    except api_client.APIAuthenticationError:
        print("ERROR: Invalid API key")
        sys.exit(1)
    except api_client.APINotFoundError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Failed to fetch lineups: {e}")
        sys.exit(1)
    
    if not lineups:
        print("No lineups found for this location")
        sys.exit(1)
    
    print(f"\nFound {len(lineups)} lineups:")
    for i, lineup in enumerate(lineups):
        print(f"  {i}: {lineup['name']} ({lineup['type']}) - {lineup.get('location', 'N/A')}")
    
    lineup_input = input("\nSelect lineup IDs (comma-separated, e.g., '0,2'): ").strip()
    if not lineup_input:
        print("At least one lineup required")
        sys.exit(1)
    
    try:
        selected_lineup_indices = [int(x.strip()) for x in lineup_input.split(',')]
    except ValueError:
        print("Invalid input. Please enter comma-separated numbers")
        sys.exit(1)
    
    selected_lineups = []
    for idx in selected_lineup_indices:
        if 0 <= idx < len(lineups):
            selected_lineups.append(lineups[idx])
        else:
            print(f"Invalid lineup index: {idx}")
            sys.exit(1)
    
    # Step 4: Timezone
    print("\nStep 4: Timezone")
    tz_input = input("Timezone (default: UTC): ").strip() or "UTC"
    try:
        user_tz = xmltv_converter.get_user_timezone(tz_input)
    except ValueError as e:
        print(f"ERROR: {e}")
        print("Examples: America/New_York, Europe/London, Asia/Tokyo")
        sys.exit(1)
    
    # Step 5: Select stations for each lineup
    print("\nStep 5: Selecting stations for each lineup...")
    all_stations = []
    
    for lineup in selected_lineups:
        print(f"\nFetching channels for {lineup['name']}...")
        try:
            channels = api_client.get_channels(lineup['lineupId'], api_key)
        except Exception as e:
            print(f"ERROR: Failed to fetch channels: {e}")
            sys.exit(1)
        
        if not channels:
            print(f"No channels found for {lineup['name']}")
            continue
        
        print(f"Found {len(channels)} channels:")
        for ch in channels:
            print(f"  {ch.get('channel', 'N/A')}: {ch.get('callSign', 'N/A')}")
        
        station_input = input(f"Select channel numbers for {lineup['name']} (comma-separated): ").strip()
        if not station_input:
            print(f"Skipping {lineup['name']}")
            continue
        
        try:
            selection = [x.strip() for x in station_input.split(',')]
        except ValueError:
            print("Invalid input. Skipping this lineup")
            continue

        stations = [entry for entry in channels if entry['channel'] in selection]
        for station in stations:
            station['lineup_id'] = lineup['lineupId']
            all_stations.append(station)
    
    if not all_stations:
        print("No stations selected")
        sys.exit(1)
    
    # Step 6: Save configuration
    config = {
        'api_key': api_key,
        'country': country,
        'postal_code': postal_code,
        'timezone': tz_input,
        'lineups': selected_lineups,
        'stations': all_stations
    }
    
    save_config(config)
    print(f"\nConfiguration complete: {len(all_stations)} stations configured")


def download(days: int = 7, output_file: str = 'xmltv_latest.xml') -> None:
    """
    Download airings and export to XMLTV format.
    
    Args:
        days: Number of days to download (1-14)
        output_file: Output filename for XMLTV
    """
    print(f"\nFetching {days}-day TV listings...")
    
    # Load configuration
    try:
        config = load_config()
    except FileNotFoundError:
        print("ERROR: No configuration found")
        print("Run: gracenote-xmltv configure")
        sys.exit(1)
    except json.JSONDecodeError:
        print("ERROR: Invalid configuration file")
        sys.exit(1)
    
    # Validate required fields
    required_fields = ['api_key', 'stations', 'timezone']
    for field in required_fields:
        if field not in config:
            print(f"ERROR: Missing '{field}' in configuration")
            sys.exit(1)
    
    if not config['stations']:
        print("ERROR: No stations configured")
        sys.exit(1)
    
    # Calculate date range
    start_date = datetime.utcnow()
    end_date = start_date + timedelta(days=days)
    
    start_iso = start_date.strftime('%Y-%m-%dT%H:%M:%SZ')
    end_iso = end_date.strftime('%Y-%m-%dT%H:%M:%SZ')
    
    # Extract station IDs
    station_ids = [(str(s['stationId']), str(s['lineup_id'])) for s in config['stations']]
    
    print(f"Fetching {len(station_ids)} stations from {start_iso} to {end_iso}...")
    
    # Fetch airings (async with retry)
    try:
        airings = api_client.get_all_airings(
            station_ids,
            config['api_key'],
            start_iso,
            end_iso
        )
    except api_client.APIAuthenticationError:
        print("ERROR: Invalid API key in configuration")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Failed to fetch airings: {e}")
        sys.exit(1)
    
    if not airings:
        print("ERROR: No airings retrieved")
        sys.exit(1)
    
    print(f"Retrieved {len(airings)} programs")
    
    # Convert to XMLTV
    print(f"Converting to XMLTV format...")
    try:
        xmltv_content = xmltv_converter.build_xmltv(
            airings,
            config['stations'],
            config['timezone']
        )
    except Exception as e:
        print(f"ERROR: Failed to convert to XMLTV: {e}")
        sys.exit(1)
    
    # Write to file (atomic)
    try:
        # Write to temp file first
        temp_file = f"{output_file}.tmp"
        with open(temp_file, 'w', encoding='utf-8') as f:
            f.write(xmltv_content)
        
        # Atomic rename (move temp to final)
        os.replace(temp_file, output_file)
        print(f"Successfully wrote {len(airings)} programs to {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to write output file: {e}")
        if os.path.exists(temp_file):
            os.unlink(temp_file)
        sys.exit(1)
