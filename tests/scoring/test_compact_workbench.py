"""Explanations are token-derived views; grading and historic schemas stay intact."""
import json

import pytest
from scoring_helpers import login, score_path
from test_template_v14 import JAVA

from app.scoring.template_explanations import explain_template

pytestmark=pytest.mark.rubric_v14


def test_java_explanation_has_real_signals_and_external_calls_only():
    code=JAVA+'\n// reader.nextInt();\nclass Use { void run(){ FastReader reader=new FastReader(); int n=reader.nextInt(); String s="reader.nextInt()"; } }\ninterface R { int nextInt(); }\n'
    result=explain_template(code,'JAVA',1,5)
    assert result['signals'][0]['lines']==[2]
    assert result['signals'][1]['lines']==[3,4]
    assert result['signals'][2]['lines']==[4]
    method=next(row for row in result['calls'] if row['name']=='nextInt')
    assert method['calls']==[9]
    assert result['external']==[]


def test_manual_utility_explanation_lists_problem_array_not_strings_or_comments():
    code='int spf[100];\nint gcd(int a,int b)\n{\n // cost[a] is irrelevant\n return spf[a]+b;\n}\nint cost[10];\n'
    result=explain_template(code,'CPP',2,6)
    assert result['external']==[{'name':'spf','declared_at':1,'lines':[5]}]
    assert 'cost' not in json.dumps(result['external'])
    java='class Main {\n static int[] spf=new int[100];\n int helper(int x){ return spf[x]; }\n}'
    assert explain_template(java,'JAVA',3,3)['external']==[{'name':'spf','declared_at':2,'lines':[3]}]
    shadow='int spf[100];\nclass Helper {\n int a(int spf){ return spf; }\n int b(int x){ return spf[x]; }\n};'
    assert explain_template(shadow,'CPP',2,5)['external']==[{'name':'spf','declared_at':1,'lines':[4]}]


def test_current_page_and_readonly_explanation_endpoint(web):
    from app.models.types import Language
    from app.models.warehouse import Submission
    web.session.get(Submission,web.identifiers[0]).code='int spf[10];\nint gcd(int x){return spf[x];}\n'
    web.session.get(Submission,web.identifiers[0]).originalLanguage=Language.CPP
    web.session.flush()
    login(web)
    page=web.client.get(score_path(web)).get_data(as_text=True)
    assert 'data-workbench="true"' in page
    assert 'workspace-splitter' in page and 'workbench-source.js' in page
    response=web.client.get(score_path(web)+'/template-explanation?start=2&end=2')
    assert response.status_code==200
    assert response.json['external']==[{'name':'spf','declared_at':1,'lines':[2]}]
    assert web.client.get(score_path(web)+'/template-explanation?start=0&end=99').status_code==400
