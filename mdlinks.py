#!/usr/bin/env python3
"""mdlinks - Extract links from Markdown. Zero deps."""
import sys,re
def main():
    src=open(sys.argv[1]).read() if len(sys.argv)>1 else sys.stdin.read()
    links=re.findall(r'\[([^\]]+)\]\(([^)]+)\)',src)
    bare=re.findall(r'(?<!\()https?://[^\s)>]+',src)
    for text,url in links:print(f'{url}  {text}')
    for url in bare:
        if not any(url==u for _,u in links):print(f'{url}')
    sys.stderr.write(f'{len(links)+len(bare)} links\n')
if __name__=='__main__':main()
