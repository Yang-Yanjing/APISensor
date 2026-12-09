"""Convert the first four columns of a paper workbook to CSV, excluding labels."""
import argparse
from pathlib import Path
import pandas as pd

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('workbook',type=Path)
parser.add_argument('output',type=Path)
args=parser.parse_args()
frame=pd.read_excel(args.workbook).iloc[:,:4].copy().fillna('')
frame.columns=['method','url','header','data']
args.output.parent.mkdir(parents=True,exist_ok=True)
frame.to_csv(args.output,index=False,encoding='utf-8')
print(f'Exported {len(frame)} observations, without reference labels, to {args.output}')
