import os, glob, re, subprocess

def patch_migration(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        code = f.read()

    enums = re.findall(r"postgresql\.ENUM\((.*?)name='(.*?)'(.*?)\)", code)
    unique_enums = {}
    for inner, name, after in enums:
        vals = re.findall(r"'[^']*'", inner)
        if name not in unique_enums:
            unique_enums[name] = vals

    upgrade_sql = ""
    downgrade_sql = ""
    for name, vals in unique_enums.items():
        val_str = ", ".join(vals)
        upgrade_sql += f"    op.execute(\"CREATE TYPE {name} AS ENUM ({val_str})\")\n"
        downgrade_sql += f"    op.execute(\"DROP TYPE {name} CASCADE\")\n"

    code = re.sub(r'(def upgrade\(\).*?:\n)', r'\1' + upgrade_sql, code, count=1)
    code = re.sub(r'(def downgrade\(\).*?:\n)', r'\1' + downgrade_sql, code, count=1)
    code = re.sub(r"(postgresql\.ENUM\([^)]+name='[^']+')(?!\s*,\s*create_type)", r"\1, create_type=False", code)
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(code)

with open('app/models/__init__.py', 'w', encoding='utf-8') as f:
    f.write("from .seed import Concept, ConceptPrerequisite, BaseTechnique, Criterion, RubricConfig, RubricWeight\n")
    f.write("from .warehouse import Problem, Learner, Submission\n")
    f.write("from .label import QualityScore, CriterionScore, EvidenceLine\n")
    f.write("__all__ = ['Concept', 'ConceptPrerequisite', 'BaseTechnique', 'Criterion', 'RubricConfig', 'RubricWeight', 'Problem', 'Learner', 'Submission', 'QualityScore', 'CriterionScore', 'EvidenceLine']\n")

subprocess.run(["flask", "db", "migrate", "-m", "init_12_models"], check=True)
files = sorted(glob.glob("migrations/versions/*.py"), key=os.path.getmtime)
patch_migration(files[-1])

with open('app/models/__init__.py', 'a', encoding='utf-8') as f:
    f.write("from .eval import EvalSet, EvalSetMember\n")
    f.write("__all__.extend(['EvalSet', 'EvalSetMember'])\n")

subprocess.run(["flask", "db", "migrate", "-m", "init_eval_sets"], check=True)
files = sorted(glob.glob("migrations/versions/*.py"), key=os.path.getmtime)
patch_migration(files[-1])
