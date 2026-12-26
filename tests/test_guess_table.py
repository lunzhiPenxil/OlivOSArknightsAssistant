"""猜干员对比表格图片（guess_table）测试。"""

import io

from PIL import Image

import OlivOSArknightsAssistant.guess_table as guess_table
import OlivOSArknightsAssistant.operators as operators


def test_render_guess_table_returns_png_rows():
    answer = operators.find_operators('阿米娅')[0]
    guesses = [
        operators.find_operators('银灰')[0],
        operators.find_operators('史都华德')[0],
        answer,
    ]
    data = guess_table.render_guess_table(answer, guesses)
    assert isinstance(data, bytes)
    assert data.startswith(b'\x89PNG')
    with Image.open(io.BytesIO(data)) as image_object:
        width, height = image_object.size
    assert width > 500
    assert height > 150


def test_render_guess_table_handles_empty_and_sparse_rows():
    answer = {
        'char_id': 'char_answer',
        'name': '答案',
        'rarity': 5,
        'profession': '术师',
        'sub_profession': '中坚术师',
        'camp': '罗德岛',
        'position': '远程位',
        'recruit': True,
    }
    assert guess_table.render_guess_table(answer, []) is None
    assert guess_table.render_guess_table(answer, [None, 'bad']) is None

    sparse = {
        'char_id': 'char_guess',
        'name': '非常非常非常非常非常非常非常非常长的测试干员名称',
        'rarity': 6,
        'profession': '',
        'sub_profession': '',
        'camp': '',
        'position': '',
        'recruit': False,
    }
    data = guess_table.render_guess_table(answer, [sparse])
    assert data and data.startswith(b'\x89PNG')

    same = dict(answer)
    data_same = guess_table.render_guess_table(answer, [same])
    assert data_same and data_same.startswith(b'\x89PNG')
