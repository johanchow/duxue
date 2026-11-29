"""Clarify input-image versus output-visual semantics in an Admin draft."""
import argparse
import json
from copy import deepcopy
from pathlib import Path

from app.agent_specs.admin_bundle import compile_bundle

MARKER = '[output-visual-boundary.v1]'
JUDGE = '''
[output-visual-boundary.v1]
visual_need、visual_evidence、visual_adequate只针对导师本轮要交付的candidate_visual，不针对学生上传的题目照片或selected_image_refs。上传照片、让你看图、检查作答或判断对错，本身都不是要求生成图。无candidate_visual时visual_evidence填“无输出图”，visual_adequate=false；不能以原图清晰或展示了作答为依据填true。仅当current_request明确要求生成/修改图，或候选正文必须依赖尚未交付的图才能成立时填requested，并在visual_evidence指出具体请求或正文依赖。批改正文已能独立说明有据的判定与检查动作时填not_needed；额外图仅能辅助理解时填helpful，不将可选帮助升级为强制交付。evidence_only阶段只核验输入报告；不因有原图要求生成图。
'''
TUTOR = '''
[output-visual-boundary.v1]
学生上传题目照片并请求批改，不等于要求你生成示意图。逐题批改以准确核验与简短反馈为主，正文可独立说明时无需附图或主动承诺“如下图”。确有教学帮助可选配图；学生明确要求画图时仍须交付。response阶段严格使用已核验报告，不重新转写题面或复制整页报告，不新增题目和数值。
'''


def upgrade(record):
    if compile_bundle(record['bundle']).digest != record['digest']:
        raise ValueError('source digest mismatch')
    result = deepcopy(record)
    result['kind'] = 'draft'
    result['migration_source'] = {k: record[k] for k in ('kind', 'id', 'revision', 'digest') if k in record}
    for path, addition in (('gates/tutoring.leak-judge.json', JUDGE), ('agents/tutoring.turn.json', TUTOR)):
        prompt = result['bundle']['files'][path]['prompt']
        if MARKER not in prompt['template']:
            prompt['template'] += '\n' + addition
    result['digest'] = compile_bundle(result['bundle']).digest
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = upgrade(json.loads(args.input.read_text()))
    with args.output.open('x') as output:
        output.write(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(result['digest'])
