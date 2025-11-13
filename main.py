#!/usr/bin/env python3
"""
gracenote-xmltv: CLI entry point
Main command dispatcher for configure and download commands
"""

import argparse
import sys
from workflows import configure, download


def main():
    """Parse CLI arguments and dispatch to appropriate workflow"""
    parser = argparse.ArgumentParser(
        prog='gracenote-xmltv',
        description='Convert Gracenote TV listings to XMLTV format'
    )
    
    subparsers = parser.add_subparsers(dest='command', required=True)
    
    # Configure command
    configure_parser = subparsers.add_parser(
        'configure',
        help='Interactive setup: select country, postal code, lineups, and channels'
    )
    configure_parser.add_argument(
        '--reset',
        action='store_true',
        help='Clear existing configuration and start fresh'
    )
    
    # Download command
    download_parser = subparsers.add_parser(
        'download',
        help='Fetch airings for configured stations and export to XMLTV'
    )
    download_parser.add_argument(
        '--days',
        type=int,
        default=7,
        choices=range(1, 15),
        help='Days ahead to download (default: 7, max: 14)'
    )
    download_parser.add_argument(
        '--output',
        default='xmltv_latest.xml',
        help='Output filename (default: xmltv_latest.xml)'
    )
    
    args = parser.parse_args()
    
    try:
        if args.command == 'configure':
            configure(reset=args.reset)
        elif args.command == 'download':
            download(days=args.days, output_file=args.output)
    except KeyboardInterrupt:
        print("\nCancelled by user", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
