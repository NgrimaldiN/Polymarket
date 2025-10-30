import os,sys
sys.path.insert(0,os.path.abspath(os.path.join(os.path.dirname(__file__),'..','src')))
from polymarket.api import get_events_by_tag

import argparse

from polymarket.db import save_events

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--tag",required=True)
    args=parser.parse_args()
    events=get_events_by_tag(args.tag)
    n=save_events(events,args.tag)
    print(f'{n} events with label {args.tag} saved')

if __name__=="__main__":
    main()