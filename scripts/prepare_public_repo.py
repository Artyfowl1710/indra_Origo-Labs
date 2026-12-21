"""Copy source into a separate, allowlisted public upload folder. Never copy profiles."""
import hashlib,json,os,re,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT.parent/'github-ready'/'indra_Origo-Labs'
DIRS=['.github','android','docker','docs','indra','origo-desktop','origo_runtime','plugins','scripts','skills','tests']
SKIP_NAMES={'.git','node_modules','__pycache__','.venv','.indra-python','.builddeps','.pytest_cache','.pytest-cache','.mypy_cache','.ruff_cache','.origo-test-temp','hermes_agent.egg-info','%SystemDrive%','.gradle','.gradle-user','.gradle-project','.android-user'}
BLOCK_PREFIXES=['indra/IMPORT_MANIFEST.json','indra/INDRA_CUSTOMIZATIONS_MANIFEST.json','indra/INDRA_SYSTEM_ARCHITECTURE_AND_OPTIMIZATIONS.md','indra/SIH-26/gateway-service/Hermes_Gateway.cmd','indra/SIH-26/gateway-service/Hermes_Gateway.vbs','indra/SIH-26/skills/.curator_state','indra/SIH-26/skills/.curator_ledger.jsonl','indra/SIH-26/skills/.hub',"indra/SIH-26/hermes-agent/apps/desktop/'/var/folders",'indra/SIH-26/hermes-agent/backend/LOCAL-SETUP.md','indra/SIH-26/hermes-agent/backend/models','indra/SIH-26/hermes-agent/backend/models-dev-upstream','indra/SIH-26/hermes-agent/backend/runtime','indra/SIH-26/hermes-agent/backend/config/llama-swap.yaml','indra/SIH-26/hermes-agent/data','indra/SIH-26/hermes-agent/outputs','indra/SIH-26/hermes-agent/logs','indra/SIH-26/hermes-agent/hermes_cli/web_dist','indra/SIH-26/hermes-agent/skills/.hub','indra/SIH-26/hermes-agent/skills/.curator_backups']
SUFFIXES={'.exe','.dll','.pyd','.so','.dylib','.gguf','.safetensors','.onnx','.pt','.pth','.bin','.sqlite','.sqlite3','.db','.db-wal','.db-shm','.pyc','.pyo','.jks','.keystore','.p12','.pfx','.key','.pem','.log','.zip','.7z','.tar','.gz','.mp4','.wav','.mp3','.m4a'}
ROOT_FILES=['.gitattributes','AGENTS.md','.env.example','.gitignore','README.md','VERSION','CONTRIBUTING.md','LICENSE','NOTICE.md','RELEASE_NOTES.md','SECURITY.md','SOUL.md','TOOLS.md','requirements.txt','requirements-local-runtime.txt','requirements-release.txt','requirements-release.lock.txt']

def copyfile(source,destination):
 destination.parent.mkdir(parents=True,exist_ok=True)
 # Windows CopyFile2 does not consistently enable long-path handling on
 # installations without the registry-wide long-path switch. Do not change it.
 def native(p):return '\\\\?\\'+str(p.resolve()) if os.name=='nt' else str(p)
 try:shutil.copyfile(native(source),native(destination))
 except OSError as exc:raise OSError(f'Public copy failed: {source.relative_to(ROOT)}') from exc

def allowed(path):
 rel=path.relative_to(ROOT);text=rel.as_posix()
 if any(part in SKIP_NAMES or part.startswith('.indra-') for part in rel.parts):return False
 if any(text==p or text.startswith(p+'/') for p in BLOCK_PREFIXES):return False
 if any(part in {'dist','dist-electron','build','out','.next','coverage','htmlcov'} for part in rel.parts):return False
 if path.name=='.env' or path.name.startswith('.env.') and path.name not in {'.env.example','.env.sample','.env.template'}:return False
 if path.name in {'local.properties','config.yaml','config.yml','credentials.json','auth.json','token.json','package-lock.json.old'} and not any(x in rel.parts for x in ['tests','fixtures','examples']):return False
 if path.suffix.lower() in SUFFIXES:return False
 if any(x in path.name.lower() for x in ['signing_key','gateway_state','runtime-state','secret-backup']):return False
 if path.is_symlink() or path.is_junction():return False
 return True

def excluded_import_entry(entry):
 value=str(entry.get('path','')).replace('\\','/').lstrip('./')
 if not value:return True
 rel=value if value.startswith('indra/') else 'indra/'+value
 parts=rel.split('/')
 if any(part in SKIP_NAMES or part.startswith('.indra-') for part in parts):return True
 if any(rel==p or rel.startswith(p+'/') for p in BLOCK_PREFIXES):return True
 if any(part in {'dist','dist-electron','build','out','.next','coverage','htmlcov'} for part in parts):return True
 if Path(value).suffix.lower() in SUFFIXES:return True
 return False

def main():
 workspace=ROOT.parent.resolve();stage_parent=(workspace/'github-ready').resolve();resolved_dest=DEST.resolve()
 if not resolved_dest.is_relative_to(workspace) or resolved_dest.parent!=stage_parent:raise ValueError('Public staging folder must remain under the workspace github-ready folder')
 if DEST.resolve().is_relative_to(ROOT.resolve()):raise ValueError('Public folder must be outside the running source tree')
 marker_text='Indra public source staging / schema-v2\n';owned_markers={'Indra public source staging / 2026-11-02\n','Indra public source staging / 2026-12-22\n',marker_text}
 DEST.parent.mkdir(parents=True,exist_ok=True)
 if DEST.exists():
  marker=DEST/'.indra-public-package'
  current=marker.read_text(encoding='utf-8') if marker.is_file() and not marker.is_symlink() else None
  if current in owned_markers:
   if DEST.resolve().parent!=stage_parent:raise ValueError('Refusing to remove a staging folder outside github-ready')
   shutil.rmtree(DEST)
  elif any(DEST.iterdir()):raise ValueError('Refusing to mix an unrecognized existing folder into the public package')
  else:DEST.rmdir()
 DEST.mkdir(parents=True,exist_ok=True)
 marker=DEST/'.indra-public-package';marker.write_text(marker_text,encoding='utf-8')
 count=total=0
 for name in ROOT_FILES:
  p=ROOT/name
  if p.is_file():copyfile(p,DEST/name)
 for folder in DIRS:
  base=ROOT/folder
  if not base.is_dir():continue
  for directory,dirs,files in os.walk(base):
   dirs[:]=[d for d in dirs if d not in SKIP_NAMES and allowed(Path(directory)/d)]
   for name in files:
    p=Path(directory)/name
    if not allowed(p):continue
    dest=DEST/p.relative_to(ROOT);copyfile(p,dest);count+=1;total+=os.stat('\\\\?\\'+str(p.resolve()) if os.name=='nt' else p).st_size
 # Preserve relative source hashes without the workstation's source path or secret-candidate names.
 manifest=json.loads((ROOT/'indra/IMPORT_MANIFEST.json').read_text(encoding='utf-8'))
 provenance=DEST/'provenance';provenance.mkdir(exist_ok=True)
 safe_files=[entry for entry in manifest['files'] if not excluded_import_entry(entry)]
 (provenance/'imported-source-hashes.json').write_text(json.dumps({'parent_repository':'https://github.com/Artyfowl1710/Indra_lok','parent_reference_commit':'8136195edc37187f08974c196e0370cdcac83280','note':'Import hashes describe the original working SIH snapshot, not a claim that all files match that public commit.','files':safe_files,'excluded_candidate_count':len(manifest['excluded_secret_candidates'])},indent=2),encoding='utf-8')
 original=DEST/'indra/SIH-26/hermes-agent/.gitignore'
 shutil.copy2(original,provenance/'imported-gitignore.txt')
 original.write_text('# Runtime artifacts are excluded by the repository root policy.\nnode_modules/\n__pycache__/\n.env\n.venv/\nhermes_cli/web_dist/\nbackend/models/\n.origo-test-temp/\n',encoding='utf-8')
 # User-supplied hero media is intentionally separate from runtime data.
 source_media=ROOT/'indra/SIH-26/hermes-agent/web/public/media'
 target_media=DEST/'indra/SIH-26/hermes-agent/web/public/media';target_media.mkdir(parents=True,exist_ok=True)
 for name in ['indra-city.mp4','indra-city-poster.png']:
  if (source_media/name).is_file():shutil.copy2(source_media/name,target_media/name)
 for p in (DEST/'docs').rglob('*.md'):
  text=p.read_text(encoding='utf-8');text=text.replace(str(ROOT),'C:/Path/To/Indra').replace(str(ROOT).replace('\\','/'),'C:/Path/To/Indra')
  text=re.sub(r'C:[/\\]Users[/\\][^/\\]+[/\\](?:OneDrive[/\\]Desktop|Downloads)[/\\]SIH-26-main','C:/Path/To/SIH-reference',text)
  p.write_text(text,encoding='utf-8')
 # Release metadata reconciles the direct runtime pins before fresh installation.
 pyproject=DEST/'indra/SIH-26/hermes-agent/pyproject.toml';text=pyproject.read_text(encoding='utf-8').replace('certifi==2026.5.20','certifi==2026.10.19').replace('cryptography==50.0.0','cryptography==50.0.2');pyproject.write_text(text,encoding='utf-8')
 (DEST/'VERSION').write_text('2.0.0-setu\n')
 package=DEST/'origo-desktop/package.json';v=json.loads(package.read_text());v['version']='2.0.0-setu';package.write_text(json.dumps(v,indent=2)+'\n')
 print(json.dumps({'public_source':str(DEST),'copied_files':count,'source_MB':round(total/1e6,2),'private_profiles_copied':False},indent=2))

if __name__=='__main__':main()
