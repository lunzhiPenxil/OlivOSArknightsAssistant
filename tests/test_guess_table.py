"""猜干员对比表格图片（guess_table）测试。"""

import io

import pytest
from PIL import Image

import OlivOSArknightsAssistant.guess_table as guess_table
import OlivOSArknightsAssistant.image as image
import OlivOSArknightsAssistant.operators as operators


def test_render_guess_table_returns_png_rows():
    if image.find_font_path() is None:
        pytest.skip('当前环境没有中文字体，无法绘制对比表格')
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


def test_cell_values_include_damage_and_hp_arrows():
    answer = {
        'char_id': 'a',
        'name': '答案',
        'rarity': 5,
        'profession': '术师',
        'sub_profession': '中坚术师',
        'camp': '罗德岛',
        'position': '远程位',
        'recruit': True,
        'stats': {'atk': 600, 'hp': 1480},
    }
    guessed = {
        'char_id': 'b',
        'name': '猜测',
        'rarity': 4,
        'profession': '近卫',
        'sub_profession': '领主',
        'camp': '炎',
        'position': '近战位',
        'recruit': False,
        'stats': {'atk': 500, 'hp': 2000},
    }
    cells = guess_table._cell_values(answer, guessed)
    assert len(cells) == len(guess_table._HEADERS)
    assert guess_table._HEADERS == ('猜测', '星级', '伤害', '血量', '分支', '阵营', '位置')
    assert guess_table._HEADERS[2:4] == ('伤害', '血量')
    assert cells[1]['matched'] is False
    assert '↑' in cells[1]['text']
    assert cells[2] == {'text': '500 ↑', 'matched': False}
    assert cells[3] == {'text': '2000 ↓', 'matched': False}
    assert cells[4] == {'text': '领主', 'matched': False}
    assert cells[5] == {'text': '炎', 'matched': False}
    assert cells[6] == {'text': '近战位', 'matched': False}

    equal = dict(guessed, rarity=5, sub_profession='中坚术师', stats={'atk': 600, 'hp': 1480})
    equal_cells = guess_table._cell_values(answer, equal)
    assert equal_cells[1] == {'text': '5★', 'matched': True}
    assert equal_cells[2] == {'text': '600', 'matched': True}
    assert equal_cells[3] == {'text': '1480', 'matched': True}
    assert equal_cells[4] == {'text': '中坚术师', 'matched': True}
    assert guess_table._numeric_cell(900, 600) == {'text': '900 ↓', 'matched': False}


def test_render_guess_table_returns_none_without_font(monkeypatch):
    answer = operators.find_operators('阿米娅')[0]
    guesses = [operators.find_operators('银灰')[0]]
    monkeypatch.setattr(image, 'find_font_path', lambda: None)
    assert guess_table.render_guess_table(answer, guesses) is None


def test_render_guess_table_handles_empty_and_sparse_rows():
    if image.find_font_path() is None:
        pytest.skip('当前环境没有中文字体，无法绘制对比表格')
    answer = {
        'char_id': 'char_answer',
        'name': '答案',
        'rarity': 5,
        'profession': '术师',
        'sub_profession': '中坚术师',
        'camp': '罗德岛',
        'position': '远程位',
        'recruit': True,
        'stats': {'atk': 600, 'hp': 1500},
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
