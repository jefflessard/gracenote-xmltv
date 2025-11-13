# gracenote-xmltv

Convert Gracenote TV listings to XMLTV format with timezone-aware scheduling and async concurrency.

## Features

- **Interactive Configuration**: Guide through country, postal code, lineup, and channel selection
- **Async Concurrent Requests**: 20 stations in ~3-4 seconds vs ~20+ sequential
- **Retry with Backoff**: Automatic retry on transient failures and rate limiting
- **Timezone-Aware**: Converts UTC to local timezone with DST support
- **XMLTV Compliant**: Generates valid XMLTV with proper element ordering
- **Atomic File Writes**: No corrupted output on failures
- **Minimal Dependencies**: Only aiohttp, tenacity, pytz (+ Python stdlib)

## Installation

### Requirements

- Python 3.8+
- pip

### Setup

```bash
# Clone or download this project
cd gracenote-xmltv

# Create virtual environment (recommended)
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run
python main.py configure
python main.py download
```

## Quick Start

### Step 1: Initial Configuration

```bash
python main.py configure
```

This interactive workflow will:
1. Prompt for Gracenote API key
2. Ask for country and postal code
3. Fetch and let you select available lineups (cable/satellite providers)
4. For each lineup, let you select specific channels
5. Confirm your timezone
6. Save everything to `config.json`

**Example:**
```
=== Gracenote XMLTV Configuration ===

Step 1: Gracenote API Key
Enter Gracenote API Key: your_api_key_here

Step 2: Location
Country code (default: USA): USA
Postal code: 27713

Step 3: Fetching available lineups...
Found 3 lineups:
  0: Time Warner Cable - Digital (Cable) - Durham, NC
  1: DIRECTV (Satellite) - Durham, NC
  2: Over-The-Air (OTA) - Durham, NC

Select lineup IDs (comma-separated, e.g., '0,2'): 0

Step 4: Timezone
Timezone (default: UTC): America/New_York

Step 5: Selecting stations for each lineup...
Fetching channels for Time Warner Cable - Digital...
Found 45 channels:
  0: WCBS - Channel 2
  1: WNET - Channel 13
  ...

Select station IDs (comma-separated): 0,1,5,10,15

Configuration complete: 5 stations configured
```

### Step 2: Download TV Listings

```bash
# Download 7 days (default)
python main.py download

# Download 14 days
python main.py download --days 14

# Save to different file
python main.py download --output /var/tv_guide/schedule.xml
```

**Output:**
```
Fetching 5-day TV listings...
Fetching 5 stations from 2025-11-03T23:56:00Z to 2025-11-08T23:56:00Z...
Retrieved 840 programs
Converting to XMLTV format...
Successfully wrote 840 programs to xmltv_latest.xml
```

### File Layout

After running:

```
gracenote-xmltv/
├── main.py                 # CLI entry point
├── workflows.py            # Configure/download workflows
├── api_client.py           # Async API client with retry
├── xmltv_converter.py      # XMLTV generation
├── config.json             # Your configuration (DON'T COMMIT)
├── xmltv_latest.xml        # Generated XMLTV output
├── requirements.txt        # Dependencies
└── .gitignore             # Git ignore rules
```

## Configuration File Format

`config.json` stores your setup (contains API key - keep private):

```json
{
  "api_key": "your-gracenote-key",
  "country": "USA",
  "postal_code": "27713",
  "timezone": "America/New_York",
  "lineups": [
    {
      "lineupId": "USA-NC32461-X",
      "name": "Time Warner Cable - Digital",
      "type": "Cable",
      "location": "Durham, NC"
    }
  ],
  "stations": [
    {
      "stationId": "11331",
      "callSign": "WCBS",
      "channel": "2",
      "lineup_id": "USA-NC32461-X",
      "preferredImage": "http://..."
    },
    ...
  ]
}
```

## Command Reference

### Configure Command

```bash
python main.py configure              # Interactive setup
python main.py configure --reset      # Clear and restart
```

**What it does:**
- Prompts for API key, location, lineups, stations, timezone
- Validates all inputs
- Saves to `config.json`

### Download Command

```bash
python main.py download                          # 7 days, default output
python main.py download --days 14                # 14 days
python main.py download --output my_guide.xml    # Custom output file
python main.py download --days 3 --output test.xml  # Both options
```

**What it does:**
- Loads `config.json`
- Fetches airings for all configured stations (async, max 5 concurrent)
- Converts to XMLTV format (timezone-aware)
- Writes atomically to output file

**Options:**
- `--days N`: Days to fetch (1-14, default 7)
- `--output FILE`: Output filename (default: xmltv_latest.xml)

## How It Works

### Architecture

```
CLI (argparse)
    ↓
workflows.py (user interaction)
    ↓
api_client.py (async HTTP + tenacity retry)
    ↓
Gracenote API
    ↓
xmltv_converter.py (timezone conversion + XMLTV generation)
    ↓
XML file
```

### Data Flow

1. **Configure Phase**
   - User selects lineups (service providers)
   - For each lineup, user selects stations (channels)
   - Timezone configured
   - All saved to `config.json`

2. **Download Phase**
   - Load configuration
   - For each station, call `/stations/{id}/airings` (async, max 5 concurrent)
   - Tenacity retry: 3 attempts, exponential backoff (1s, 2s, 4s, max 10s)
   - Respects rate-limit (429) Retry-After header
   - Aggregate all airings
   - Convert datetimes: ISO 8601 UTC → XMLTV format (timezone-localized)
   - Generate XMLTV XML using ElementTree
   - Atomically write to file

### Performance

- **Sequential**: 20 stations × 1s each = ~20+ seconds
- **Async (5 concurrent)**: 20 stations / 5 = 4 requests × 1s = ~4 seconds
- **With caching**: Even faster on repeated runs

## Error Handling

### Common Issues

**"No configuration found"**
```
$ python main.py download
ERROR: No configuration found
Run: gracenote-xmltv configure
```
→ Solution: Run `python main.py configure` first

**"Invalid API key"**
```
ERROR: Invalid API key in configuration
```
→ Solution: Run `python main.py configure` to update API key

**"No lineups found for this location"**
```
ERROR: No lineups found for USA 12345
```
→ Solution: Check postal code validity

**"Rate limited" (429)**
→ Automatic: Tenacity waits and retries (respects Retry-After header)

**"Station not found" (404)**
→ Automatic: Logged as warning, continues with other stations

## Timezone Support

Full IANA timezone database support via `pytz`:

- `America/New_York` (EST/EDT)
- `America/Chicago` (CST/CDT)
- `America/Denver` (MST/MDT)
- `America/Los_Angeles` (PST/PDT)
- `Europe/London`, `Europe/Paris`, etc.
- `Asia/Tokyo`, `Asia/Hong_Kong`, etc.
- `Australia/Sydney`, etc.
- UTC

Example XMLTV output with timezone:
```xml
<programme start="20251103150000 -0500" stop="20251103160000 -0500" channel="11331">
  <title>The Late Show</title>
  ...
</programme>
```

Times are automatically adjusted for DST transitions.

## XMLTV Output Format

Generated XMLTV is fully compliant with standard EPG applications:

```xml
<?xml version="1.0"?>
<tv generator-info-name="gracenote-xmltv">
  <channel id="11331">
    <display-name lang="en">WCBS</display-name>
    <icon src="http://..."/>
  </channel>
  ...
  <programme start="20251103200000 -0500" stop="20251103210000 -0500" channel="11331">
    <title lang="en">The Late Show with Stephen Colbert</title>
    <desc lang="en">Stephen talks with guests about their latest projects.</desc>
    <category lang="en">Talk</category>
    <credits>
      <presenter>Stephen Colbert</presenter>
    </credits>
    <date>2025</date>
    <rating system="TV">
      <value>TV-14</value>
    </rating>
    <icon src="http://..."/>
  </programme>
  ...
</tv>
```

## Dependencies Explained

- **aiohttp**: Async HTTP client (concurrent requests, connection pooling)
- **tenacity**: Automatic retry with exponential backoff (handles transient failures)
- **pytz**: DST-aware timezone conversion (Python stdlib's `datetime.timezone` insufficient)

All other functionality uses Python standard library (json, argparse, xml, asyncio, logging, etc.)

## Troubleshooting

### Debug Output

Enable logging to see what's happening:

```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

### Check Configuration

```bash
cat config.json  # View current configuration
```

### Dry Run

Test API connectivity without downloading full 7 days:

```bash
python main.py download --days 1
```

### Manual API Testing

```python
import api_client

lineups = api_client.get_lineups("USA", "27713", "YOUR_API_KEY")
print(lineups)
```

## API Rate Limits

Gracenote API rate limits:
- Default: Varies by account tier
- If hit: tenacity automatically waits per Retry-After header
- Max retries: 3 attempts with exponential backoff

Bounded concurrency (5 at a time) is polite to the API server.

## Future Enhancements

Possible additions (but NOT in V1):
- Output format options (JSON, M3U)
- Local caching of responses
- Configuration profiles (multiple setups)
- Web UI
- Scheduled downloads
- Full text search
- Kodi integration

## Contributing

This is a personal project. Feel free to adapt for your needs.

## License

MIT License - See LICENSE file

## Support

Check Gracenote Developer Portal: https://developer.tmsapi.com/

Gracenote Documentation: https://documentation.gracenote.com/

## Glossary

- **Lineup**: Service provider (cable, satellite, OTA)
- **Station**: Individual TV channel
- **Airing**: Single program scheduled on a channel at a specific time
- **EPG**: Electronic Program Guide (TV schedule)
- **XMLTV**: XML format for TV listings
- **IANA Timezone**: Standard timezone database (e.g., America/New_York)
