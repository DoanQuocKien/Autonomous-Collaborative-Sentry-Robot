"""Download the public datasets listed in docs/ReID Datasets.md into data/public/<name>/ (gitignored, never commit/upload).

python -m tools.fetch_public_data --list                 # names, sizes, route
python -m tools.fetch_public_data market1501 msmt17      # download those (HF and Google Drive routes only)
python -m tools.fetch_public_data --all-direct --dry-run # show what would be fetched
Baidu, request-form and agreement routes are 'manual': the tool prints the steps and does nothing else.
Sizes come from the Hugging Face API / READMEs on 2026-11-27. Needs huggingface_hub and gdown (both in the sentry env).
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'data' / 'public'

# kind: hf = (repo_id, [allow patterns]); gdrive = (file id); manual = text
DATA = {
    'market1501': dict(kind='hf', repo='aveocr/Market-1501-v15.09.15.zip', allow=['Market-1501-v15.09.15.zip'], gb=0.15,
                       note='third-party mirror, no licence stated; official: http://www.liangzheng.org/Project/project_reid.html'),
    'msmt17': dict(kind='hf', repo='xianpeijie/MSMT17_V1', allow=['MSMT17_V1.zip'], gb=2.56, note='mirror, no licence stated'),
    'osnet_weights_extra': dict(kind='hf', repo='aveocr/Market-1501-v15.09.15.zip',
                                allow=['osnet_ms_d_c.pth.tar', 'osnet_x1_0_msmt17*.pth'], gb=0.07,
                                note='OSNet checkpoints trained on MSMT17 / multi-source, same mirror: compare with our weights/'),
    'dancetrack': dict(kind='hf', repo='noahcao/dancetrack', allow=['*'], gb=17.7, note='annotations CC BY-NC 4.0 / videos non-commercial'),
    'harmony4d_sword2_test': dict(kind='hf', repo='Jyun-Ting/Harmony4D', allow=['test/05_sword2.zip'], gb=8.8,
                                  note='fencing close contact; whole set is 352 GB: only this split'),
    'personx_models': dict(kind='gdrive', ids={'models': '1SJ0qeKkEr7KMlk-JaeMghsJkNxRQTXcs',
                                               'backgrounds': '17QlzY6ai84SkrCmCOzemPMx9FjWyBPW8',
                                               'images': '1hiHoDt3u7_GfeICMdEBt2Of8vXr1RF-U'}, gb=None,
                           note='PersonX 3D models, 6 backgrounds, images (Google Drive from the PersonX README; sizes not checked)'),
    'randperson_subset': dict(kind='gdrive', ids={'subset': '1qIFvTPt1q37_xWeGbFumZag6uAx9c4--'}, gb=None,
                              note='132,145-image subset; full set on Baidu'),
    'pku_reid': dict(kind='manual', note='gdown is refused on the Drive id; use OpenXLab OpenDataLab/PKU-Reid (4 MB, 114 ids x 16 imgs, 128x48): '
                                         'pip install openxlab in a separate venv, set PYTHONUTF8=1, login with your own AK/SK (never commit them), '
                                         'download(dataset_repo, source_path="/raw/PKU-Reid-Dataset.zip"). Done 2026-11-27'),
    'harper': dict(kind='manual', note='git clone https://github.com/intelligolabs/HARPER ; python download/harper_only_3d_downloader.py '
                                       '(3D only, no robot images); OneDrive link on https://intelligolabs.github.io/HARPER/'),
    'ltcc': dict(kind='manual', note='sign the Database Release Agreement (https://naiq.github.io/LTCC_Perosn_ReID.html) and e-mail the authors'),
    'prcc': dict(kind='manual', note='Google Drive/Baidu link on http://www.isee-ai.cn/~yangqize/clothing.html (Drive id not read yet)'),
    'deepchange': dict(kind='manual', note='signed access agreement from an institutional e-mail; links expire in 24 h'),
    'jrdb': dict(kind='manual', note='register at https://jrdb.erc.monash.edu.au/register then download from the portal'),
    'epfl_multicam': dict(kind='manual', note='links on https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/ (Laboratory, Terrace, Campus, Passageway)'),
    'scand': dict(kind='manual', note='Dataverse doi:10.18738/T8/0PRYRH'),
    'amass_babel': dict(kind='manual', note='register at https://amass.is.tue.mpg.de and https://babel.is.tue.mpg.de (SMPL-X licence: non-commercial)'),
    'cmu_mocap': dict(kind='manual', note='free download, also inside AMASS'),
    'ntu_rgbd': dict(kind='manual', note='request form with a faculty supervisor: https://rose1.ntu.edu.sg/dataset/actionRecognition/'),
    'boxingvi': dict(kind='manual', note='open Google Drive folder linked from https://github.com/Bikudebug/BoxingVI'),
    'unrealperson': dict(kind='manual', note='see Download.md in https://github.com/FlyHighest/UnrealPerson'),
    'clonedperson': dict(kind='manual', note='Drive folder 1mUR6lmSzSS6i6eF2qR-qiPUxngcnKJoe (README of Yanan-Wang-cs/ClonedPerson)'),
}


def fetch(name, dry):
    d = DATA[name]
    out = ROOT / name
    if d['kind'] == 'manual':
        print('[manual] %s: %s' % (name, d['note']))
    elif dry:
        print('[dry-run] %s -> %s (%s GB)' % (name, out, d.get('gb')))
    elif d['kind'] == 'hf':
        from huggingface_hub import snapshot_download
        snapshot_download(d['repo'], repo_type='dataset', local_dir=str(out), allow_patterns=d['allow'])
    else:
        import gdown
        out.mkdir(parents=True, exist_ok=True)
        for k, i in d['ids'].items():
            gdown.download(id=i, output=str(out / (k + '.bin')), quiet=False)   # rename by hand after checking the file type


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('names', nargs='*')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--all-direct', action='store_true', help='every hf/gdrive entry')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    if a.list or not (a.names or a.all_direct):
        for n, d in DATA.items():
            print('%-22s %-7s %6s GB  %s' % (n, d['kind'], d.get('gb') or '?', d['note'][:90]))
    names = [n for n, d in DATA.items() if d['kind'] != 'manual'] if a.all_direct else a.names
    for n in names:
        try:
            fetch(n, a.dry_run)
        except Exception as e:   # one blocked link (Drive quota, permissions) must not stop the rest
            print('[FAILED] %s: %s' % (n, str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__))
