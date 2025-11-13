#!/usr/bin/env python3

"""
xmltv_converter.py: Convert Gracenote OnConnect JSON airings to XMLTV format

Comprehensive mapping of Gracenote /stations/:stationId/airings API response
to XMLTV DTD with validation against TVHeadEnd xmltv.c parser implementation.

Supports timezone-aware datetime conversion, episode numbering systems (xmltv_ns,
dd_progid), qualifier parsing per official Gracenote specification, and all
standard XMLTV programme/channel elements.

References:
  - TVHeadEnd parser: xmltv.c (2012) - Episode numbering, rating conversion, video quality
  - Gracenote qualifiers: https://developer.tmsapi.com/page/Schedule_Qualifiers
  - XMLTV DTD: xmltv.dtd - Element/attribute specification
  - TVHeadEnd docs: https://docs.tvheadend.org/documentation/development/xmltv/input/episode-numbering
"""

import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List, Dict, Any, Optional
import pytz
import re

from gracenote_etsi_mapping import get_category_name
 
def get_user_timezone(tz_string: str) -> pytz.timezone:
    try:
        return pytz.timezone(tz_string)
    except pytz.exceptions.UnknownTimeZoneError:
        raise ValueError(f"Invalid timezone: {tz_string}")

def build_xmltv(airings: List[Dict[str, Any]], stations: List[Dict[str, Any]], tz_string: str) -> str:
    cv = GracenoteToXMLTV(tz_string)
    return cv.convert(airings)

def xml_escape(str):
    return str

class GracenoteToXMLTV:
    """Converter from Gracenote API JSON airings to XMLTV XML format."""

    def __init__(self, user_tz: Optional[str] = 'UTC', url_prefix: Optional[str] = 'http://tmsimg.com'):
        """
        Initialize converter with target timezone and CDN URL prefix.

        Args:
            user_tz: Target timezone for datetime conversion (e.g., 'America/Toronto', 'UTC')
            url_prefix: CDN domain prefix for image URIs (e.g., 'http://demo.tmsimg.com')
        """
        try:
            self.user_tz = pytz.timezone(user_tz) if user_tz else pytz.UTC
        except pytz.exceptions.UnknownTimeZoneError:
            self.user_tz = pytz.UTC

        self.url_prefix = url_prefix or 'http://tmsimg.com'

    def _parse_iso8601_to_xmltv(self, iso_string: str) -> str:
        """
        Convert ISO 8601 UTC datetime to XMLTV format with timezone offset.

        Input:  "2025-11-04T14:30Z"
        Output: "20251104143000 +0000" (or with user timezone offset)

        Per TVHeadEnd _xmltv_str2time() logic.
        """
        try:
            dt_utc = datetime.fromisoformat(iso_string.replace('Z', '+00:00'))
            dt_local = dt_utc.astimezone(self.user_tz)
            date_part = dt_local.strftime('%Y%m%d%H%M%S')
            offset_str = dt_local.strftime('%z') or '+0000'
            return f"{date_part} {offset_str}"
        except Exception as e:
            print(f"Error parsing datetime {iso_string}: {e}")
            return "00000000000000 +0000"

    def _convert_episode_to_xmltv_ns(self, season_num: Optional[int],
                                     episode_num: Optional[int],
                                     part_num: Optional[int] = None) -> Optional[str]:
        """
        Convert Gracenote 1-indexed season/episode to XMLTV zero-indexed format.

        Gracenote: seasonNum=7, episodeNum=33 (1-indexed)
        XMLTV xmltv_ns: "6.32.0" (zero-indexed per standard)

        Per TVHeadEnd parse_xmltv_ns_episode() logic - converts back to 1-indexed internally.
        """
        if season_num is None or episode_num is None:
            return None

        s = int(season_num) - 1
        e = int(episode_num) - 1
        p = int(part_num) - 1 if part_num else 0

        return f"{s}.{e}.{p}"

    def _parse_video_quality(self, quality_str: str) -> Dict[str, Any]:
        """
        Parse video quality string to extract HD level and line count.

        Examples:
        - "HD 720p" → {hd: 1, lines: 720, widescreen: True}
        - "FHD 1080p" → {hd: 2, lines: 1080, widescreen: True}
        - "UHDTV" → {hd: 3, lines: 2160, widescreen: True}

        Per TVHeadEnd xmltv_parse_vid_quality() substring matching logic.
        """
        if not quality_str:
            return {}

        quality_str = quality_str.upper()
        result = {}

        # Detect HD level via substring matching
        if 'UHD' in quality_str or '4K' in quality_str or '2160' in quality_str:
            result['hd'] = 3
            result['lines'] = 2160
            result['widescreen'] = True
        elif 'FHD' in quality_str or '1080' in quality_str or '1716' in quality_str:
            result['hd'] = 2
            result['lines'] = 1080 if '1080' in quality_str else 1716
            result['widescreen'] = True
        elif 'HD' in quality_str or '720' in quality_str:
            result['hd'] = 1
            result['lines'] = 720
            result['widescreen'] = True

        # Detect line count if not already set
        if 'lines' not in result:
            for resolution in ['2160', '1716', '1080', '720', '576', '480']:
                if resolution in quality_str:
                    result['lines'] = int(resolution)
                    if int(resolution) >= 720:
                        result['widescreen'] = True
                    break

        return result

    def _process_qualifiers(self, qualifiers: List[str]) -> Dict[str, Any]:
        """
        Process qualifier array per official Gracenote specification.

        Maps qualifiers to XMLTV elements:
        - CC → subtitles/teletext
        - HD/HDTV/UHDTV → video/quality
        - Letterbox → widescreen flag
        - Live → is_live flag
        - New/Premiere → <new/> and <premiere/> elements
        - Stereo/Dolby/etc → audio/stereo

        Skips non-standard qualifiers: 3D, DVS, EI, Enhanced, Delay, etc.

        Reference: https://developer.tmsapi.com/page/Schedule_Qualifiers
        """
        result = {
            'is_subtitled': False,
            'is_deafsigned': False,
            'is_live': False,
            'is_new': False,
            'is_premiere': False,
            'is_widescreen': False,
            'stereo_mode': None,
            'video_quality': {},
        }

        if not qualifiers:
            return result

        for q in qualifiers:
            q_upper = str(q).upper()

            # Accessibility qualifiers
            if 'CC' in q_upper or 'CLOSED CAPTIONS' in q_upper:
                result['is_subtitled'] = True
            elif 'DEAF' in q_upper or 'SDH' in q_upper:
                result['is_deafsigned'] = True

            # Status qualifiers
            elif 'LIVE' in q_upper:
                result['is_live'] = True
            elif 'NEW' in q_upper:
                result['is_new'] = True
            elif 'PREMIERE' in q_upper:
                result['is_premiere'] = True

            # Aspect ratio qualifier
            elif 'LETTERBOX' in q_upper:
                result['is_widescreen'] = True

            # Audio mode qualifiers
            elif 'STEREO' in q_upper:
                result['stereo_mode'] = 'stereo'
            elif 'MONO' in q_upper:
                result['stereo_mode'] = 'mono'
            elif 'DOLBY DIGITAL' in q_upper:
                result['stereo_mode'] = 'dolby digital'
            elif 'DOLBY' in q_upper:
                result['stereo_mode'] = 'dolby'
            elif 'SURROUND' in q_upper:
                result['stereo_mode'] = 'surround'
            elif 'BILINGUAL' in q_upper:
                result['stereo_mode'] = 'bilingual'

            # Video quality parsing
            vq = self._parse_video_quality(q)
            if vq:
                result['video_quality'].update(vq)

            # Non-standard qualifiers (skipped):
            # 3D, Cable in Classroom, Cont'd, DD, DD 5.1, Delay, EI, Enhanced,
            # Joined in progress, Left in progress, Parental Advisory, Repeat (sports),
            # Season Finale, Season Premiere, Series Finale, Series Premiere,
            # Subject to blackout, Tape, Time Approximate, DVS, HDTV (handled via HD parsing)

        return result

    def _extract_credits_by_type(self, credits_obj: Dict[str, Any],
                                 credit_type: str) -> List[str]:
        """
        Extract list of names for credit type, handling pipe-separated names.

        Per TVHeadEnd: Truncate each name to 255 chars.
        """
        if credit_type not in credits_obj:
            return []

        names = credits_obj[credit_type]
        if not isinstance(names, list):
            names = [names]

        result = []
        for name in names:
            if isinstance(name, str):
                parts = [p.strip() for p in name.split('|')]
                result.extend([p[:255] for p in parts if p])

        return result

    def _build_channel_element(self, station: Dict[str, Any]) -> ET.Element:
        """
        Build XMLTV <channel> element from station data.

        Display-names in order of canonicality:
        1. callSign (FCC/official identifier)
        2. channel (viewer-facing number)
        3. affiliateCallSign (network affiliation)
        """
        station_id = str(station.get('stationId') or station.get('callSign') or 'UNKNOWN')

        channel = ET.Element('channel')
        channel.set('id', station_id)

        display_names_seen = set()

        # Add display-names in order of preference
        for name in [
            station.get('callSign'),
            station.get('channel'),
            station.get('affiliateCallSign'),
        ]:
            if name and name not in display_names_seen:
                display_name_elem = ET.SubElement(channel, 'display-name')
                display_name_elem.text = xml_escape(str(name))
                display_names_seen.add(name)

        # Station icon/logo
        icon_uri = None
        if station.get('preferredImage'):
            icon_uri = station['preferredImage'].get('uri')

        if icon_uri:
            icon_elem = ET.SubElement(channel, 'icon')
            icon_elem.set('src', xml_escape(f"{self.url_prefix}/{str(icon_uri)}"))

        return channel

    def _build_programme_element(self, airing: Dict[str, Any],
                                  qualifiers_parsed: Dict[str, Any]) -> ET.Element:
        """
        Build complete XMLTV <programme> element from airing and program data.

        Implements all standard XMLTV elements with proper TVHeadEnd parser compatibility.
        """
        programme = ET.Element('programme')

        # Required attributes: start, stop, channel
        start_time = self._parse_iso8601_to_xmltv(airing['startTime'])
        stop_time = self._parse_iso8601_to_xmltv(airing['endTime'])
        channel_id = airing.get('station', {}).get('stationId') or airing.get('station', {}).get('callSign') or 'UNKNOWN'

        programme.set('start', start_time)
        programme.set('stop', stop_time)
        programme.set('channel', str(channel_id))

        program = airing.get('program', {})

        # === TITLE (required) ===
        title_lang = program.get('titleLang', 'en')
        title_text = program.get('title') or airing.get('title', 'Unknown')

        title_elem = ET.SubElement(programme, 'title')
        if title_lang:
            title_elem.set('lang', title_lang)
        title_elem.text = xml_escape(str(title_text))

        # === SUB-TITLE (episode title) ===
        if program.get('episodeTitle'):
            subtitle_elem = ET.SubElement(programme, 'sub-title')
            if title_lang:
                subtitle_elem.set('lang', title_lang)
            subtitle_elem.text = xml_escape(program['episodeTitle'])

        # === DESCRIPTION ===
        desc_lang = program.get('descriptionLang', title_lang)
        desc_text = program.get('longDescription') or program.get('shortDescription')

        if desc_text:
            desc_elem = ET.SubElement(programme, 'desc')
            if desc_lang:
                desc_elem.set('lang', desc_lang)
            desc_elem.text = xml_escape(str(desc_text))

        # === CREDITS ===
        credits_data = {}
        if program.get('topCast'):
            credits_data['actor'] = program['topCast']
        if program.get('directors'):
            credits_data['director'] = program['directors']

        if credits_data:
            credits_elem = ET.SubElement(programme, 'credits')

            for actor in self._extract_credits_by_type(credits_data, 'actor'):
                actor_elem = ET.SubElement(credits_elem, 'actor')
                actor_elem.text = xml_escape(actor)

            for director in self._extract_credits_by_type(credits_data, 'director'):
                director_elem = ET.SubElement(credits_elem, 'director')
                director_elem.text = xml_escape(director)

        # === DATE (production/release date) ===
        date_text = None

        if program.get('releaseDate'):
            try:
                date_obj = datetime.strptime(program['releaseDate'], '%Y-%m-%d')
                date_text = date_obj.strftime('%Y%m%d')
            except (ValueError, TypeError):
                pass

        if not date_text and program.get('releaseYear'):
            date_text = str(program['releaseYear'])

        if date_text:
            date_elem = ET.SubElement(programme, 'date')
            date_elem.text = date_text

        # === CATEGORY (genres) ===
        if program.get('entityType') == 'Movie':
            category_elem = ET.SubElement(programme, 'category')
            category_elem.set('lang', 'en')
            category_elem.text = xml_escape('Movie')
        for genre in program.get('genres', []):
            category_elem = ET.SubElement(programme, 'category')
            category_elem.set('lang', 'en')
            category_elem.text = xml_escape(str(get_category_name(genre)))

        # === EPISODE-NUM (multiple systems for TVHeadEnd compatibility) ===

        # System 1: xmltv_ns (0-indexed format per XMLTV standard)
        season_num = program.get('seasonNum')
        episode_num = program.get('episodeNum')
        if season_num is not None and episode_num is not None:
            xmltv_ns_format = self._convert_episode_to_xmltv_ns(season_num, episode_num)
            if xmltv_ns_format:
                epnum_elem = ET.SubElement(programme, 'episode-num')
                epnum_elem.set('system', 'xmltv_ns')
                epnum_elem.text = xmltv_ns_format

        # System 2: dd_progid (series linking via seriesId)
        # TVHeadEnd parse_xmltv_dd_progid() parses SH prefix to set serieslink_uri
        series_id = program.get('seriesId')
        if series_id:
            epnum_elem = ET.SubElement(programme, 'episode-num')
            epnum_elem.set('system', 'dd_progid')
            epnum_elem.text = f"ddprogid://gracenote/SH{series_id}"

        # System 3: dd_progid (episode linking via tmsId with EP prefix)
        # TVHeadEnd parse_xmltv_dd_progid() parses EP prefix to derive episode number
        # and parent series URI
        tms_id = program.get('tmsId')
        if tms_id and tms_id.startswith('EP'):
            epnum_elem = ET.SubElement(programme, 'episode-num')
            epnum_elem.set('system', 'dd_progid')
            epnum_elem.text = f"ddprogid://gracenote/{tms_id}"

        # === PREVIOUSLY-SHOWN (repeat indicator) ===
        if program.get('origAirDate'):
            previously_shown_elem = ET.SubElement(programme, 'previously-shown')
            orig_air_dt = self._parse_iso8601_to_xmltv(program['origAirDate'] + 'T00:00Z')
            previously_shown_elem.set('start', orig_air_dt)

        # === PREMIERE / NEW ===
        # Check qualifiers array for "Premiere" and "New" strings
        qualifiers_lower = [str(q).lower() for q in airing.get('qualifiers', [])]

        if 'premiere' in qualifiers_lower:
            ET.SubElement(programme, 'premiere')

        if 'new' in qualifiers_lower:
            ET.SubElement(programme, 'new')

        # === SUBTITLES / ACCESSIBILITY ===
        if qualifiers_parsed['is_subtitled']:
            subtitles_elem = ET.SubElement(programme, 'subtitles')
            subtitles_elem.set('type', 'teletext')

        if qualifiers_parsed['is_deafsigned']:
            subtitles_elem = ET.SubElement(programme, 'subtitles')
            subtitles_elem.set('type', 'deaf-signed')

        # === RATING ===
        for rating in program.get('ratings', []):
            rating_elem = ET.SubElement(programme, 'rating')
            rating_system = rating.get('body', 'Unknown')
            rating_elem.set('system', xml_escape(str(rating_system)))

            value_elem = ET.SubElement(rating_elem, 'value')
            value_elem.text = xml_escape(str(rating.get('code', '')))

        # === VIDEO ===
        video_data = qualifiers_parsed['video_quality']
        is_widescreen = qualifiers_parsed['is_widescreen'] or video_data.get('widescreen', False)

        if video_data or is_widescreen:
            video_elem = ET.SubElement(programme, 'video')

            if video_data.get('hd') or video_data.get('lines'):
                quality_elem = ET.SubElement(video_elem, 'quality')
                if video_data.get('hd') == 1:
                    quality_elem.text = 'HDTV'
                elif video_data.get('hd') == 2:
                    quality_elem.text = 'FHD'
                elif video_data.get('hd') == 3:
                    quality_elem.text = 'UHD'
                elif video_data.get('lines'):
                    quality_elem.text = str(video_data['lines'])

            # Add aspect ratio for widescreen content
            if is_widescreen:
                aspect_elem = ET.SubElement(video_elem, 'aspect')
                aspect_elem.text = '16:9'

        # === AUDIO ===
        if qualifiers_parsed['stereo_mode']:
            audio_elem = ET.SubElement(programme, 'audio')
            stereo_elem = ET.SubElement(audio_elem, 'stereo')
            stereo_elem.text = qualifiers_parsed['stereo_mode']

        # === PROGRAMME ICON ===
        prog_icon_uri = None
        if program.get('preferredImage'):
            prog_icon_uri = program['preferredImage'].get('uri')

        if prog_icon_uri:
            icon_elem = ET.SubElement(programme, 'icon')
            icon_elem.set('src', xml_escape(f"{self.url_prefix}/{str(prog_icon_uri)}"))

        # === LENGTH ===
        if airing.get('duration'):
            length_elem = ET.SubElement(programme, 'length')
            length_elem.set('units', 'minutes')
            length_elem.text = str(airing['duration'])

        return programme

    def convert(self, airings: List[Dict[str, Any]]) -> str:
        """
        Convert list of Gracenote airings to XMLTV XML string.

        Args:
            airings: List of airing objects from Gracenote /stations/:stationId/airings API

        Returns:
            XMLTV XML string with XML declaration and DOCTYPE
        """
        root = ET.Element('tv')
        root.set('generator-info-name', 'gracenote-xmltv-converter')
        root.set('source-info-name', 'Gracenote OnConnect')
        root.set('source-data-url', 'https://developer.tmsapi.com/')

        # Extract unique stations
        stations_map = {}
        for airing in airings:
            station = airing.get('station', {})
            station_id = str(station.get('stationId') or station.get('callSign') or 'UNKNOWN')
            if station_id not in stations_map:
                stations_map[station_id] = station

        # Add channel elements (one per unique station)
        for station_id, station in stations_map.items():
            channel_elem = self._build_channel_element(station)
            root.append(channel_elem)

        # Add programme elements (one per airing)
        for airing in airings:
            qualifiers_parsed = self._process_qualifiers(airing.get('qualifiers', []))
            programme_elem = self._build_programme_element(airing, qualifiers_parsed)
            root.append(programme_elem)

        # Format and return XML
        ET.indent(root, space='  ', level=0)
        xml_string = '<?xml version="1.0" encoding="UTF-8"?>\n'
        xml_string += '<!DOCTYPE tv SYSTEM "xmltv.dtd">\n'
        xml_string += ET.tostring(root, encoding='unicode')

        return xml_string


def main():
    """Example usage with mock data."""
    converter = GracenoteToXMLTV(
        user_tz='America/Toronto',
        url_prefix='http://demo.tmsimg.com'
    )

    # Example: single airing with all supported fields
    example_airing = {
        "startTime": "2025-11-04T17:00Z",
        "endTime": "2025-11-04T17:30Z",
        "duration": 30,
        "qualifiers": ["CC", "HD 720p", "HDTV", "Live", "New"],
        "channels": ["2.1"],
        "program": {
            "tmsId": "SH006819690000",
            "rootId": "256575",
            "seriesId": "256575",
            "subType": "Series",
            "title": "Le téléjournal midi",
            "releaseYear": 2004,
            "releaseDate": "2004-08-16",
            "origAirDate": "2004-08-16",
            "titleLang": "fr-CA",
            "descriptionLang": "fr-CA",
            "entityType": "Show",
            "genres": ["News"],
            "longDescription": "Le point sur l'actualité avec les journalistes sur le terrain au pays et ailleurs dans le monde.",
            "shortDescription": "Le point sur l'actualité avec les journalistes sur le terrain au pays et ailleurs dans le monde.",
            "seasonNum": 1,
            "episodeNum": 100,
            "topCast": ["Christian Latreille"],
            "directors": ["Director Name"],
            "ratings": [{"body": "Canadian Parental Rating", "code": "G"}],
            "preferredImage": {
                "width": "240",
                "height": "360",
                "uri": "assets/p256575_b_v12_ah.jpg?w=240&h=360",
                "category": "Banner-L1",
                "text": "yes",
                "primary": "true",
                "tier": "Series"
            }
        },
        "station": {
            "stationId": "45867",
            "callSign": "CBFTDT",
            "channel": "2.1",
            "affiliateCallSign": "SRC",
            "affiliateId": "16371",
            "videoQuality": {
                "signalType": "Digital",
                "truResolution": "HD 720p",
                "videoType": "HDTV"
            },
            "preferredImage": {
                "width": "360",
                "height": "270",
                "uri": "assets/s16371_ll_h15_ae.png?w=360&h=270",
                "category": "Logo",
                "primary": "true"
            }
        }
    }

    xmltv_output = converter.convert([example_airing])
    print(xmltv_output)


if __name__ == '__main__':
    main()
