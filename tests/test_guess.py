"""猜干员小游戏逻辑（guess）测试。"""

import OlivOSArknightsAssistant.guess as guess
import OlivOSArknightsAssistant.operators as operators


class _FixedRng:
    def __init__(self, operator):
        self.operator = operator

    def choice(self, sequence):
        return self.operator


def test_choose_and_start_game():
    amiya = operators.find_operators('阿米娅')[0]
    assert guess.choose_operator(_FixedRng(amiya)) is amiya
    state = guess.start_game(_FixedRng(amiya))
    assert state['char_id'] == amiya['char_id']
    assert state['guesses'] == 0
    assert state['hints'] == 0
    assert state['guessed_ids'] == []
    assert isinstance(state['started_ts'], int)
    assert state['started_ts'] > 0


def test_normalize_state():
    valid = {
        'char_id': 'char_002_amiya',
        'guesses': 2,
        'hints': 1,
        'guessed_ids': ['char_172_svrash'],
        'started_ts': 1700000000,
    }
    assert guess.normalize_state(valid) == valid

    clamped = guess.normalize_state({'char_id': 'char_002_amiya', 'guesses': -3, 'hints': 9, 'started_ts': 'bad'})
    assert clamped == {
        'char_id': 'char_002_amiya',
        'guesses': 0,
        'hints': 3,
        'guessed_ids': [],
        'started_ts': 0,
    }

    fallback = guess.normalize_state({'char_id': 'char_002_amiya', 'guesses': 'x', 'hints': None, 'started_ts': None})
    assert fallback == {
        'char_id': 'char_002_amiya',
        'guesses': 0,
        'hints': 0,
        'guessed_ids': [],
        'started_ts': 0,
    }

    bad_hints = guess.normalize_state({'char_id': 'char_002_amiya', 'guesses': 1, 'hints': 'x', 'started_ts': 0})
    assert bad_hints == {
        'char_id': 'char_002_amiya',
        'guesses': 1,
        'hints': 0,
        'guessed_ids': [],
        'started_ts': 0,
    }

    history = [f'char_{index}' for index in range(15)] + ['char_1', '']
    normalized_history = guess.normalize_state({
        'char_id': 'char_002_amiya',
        'guesses': 0,
        'hints': 0,
        'guessed_ids': history,
        'started_ts': 0,
    })
    assert len(normalized_history['guessed_ids']) == guess.GUESS_HISTORY_LIMIT
    assert normalized_history['guessed_ids'][-1] == 'char_14'
    assert (
        guess.normalize_state({
            'char_id': 'char_002_amiya',
            'guessed_ids': 'not-a-list',
        })['guessed_ids']
        == []
    )

    assert guess.normalize_state(None) is None
    assert guess.normalize_state([]) is None
    assert guess.normalize_state({'char_id': ''}) is None
    assert guess.normalize_state({'char_id': 123}) is None
    assert guess.normalize_state({'char_id': 'char_missing'}) is None


def test_initial_hint_and_hint_list():
    amiya = operators.find_operators('阿米娅')[0]
    assert guess.format_initial_hint(amiya) == '提示：★★★★★ 分支：中坚术师'
    hints = guess.hint_list(amiya)
    assert len(hints) == 3
    assert '分支：中坚术师' in hints[0]
    assert '子职业' not in hints[0]
    assert '阵营：罗德岛' in hints[0]
    assert '位置：远程位' in hints[0]
    assert hints[1].startswith('特性：')
    assert hints[2] == '名称：阿○○（3 个字）'

    sparse = {'name': '', 'rarity': 3, 'profession': '近卫', 'trait': '甲' * 80}
    assert guess.format_initial_hint(sparse) == '提示：★★★'
    sparse_hints = guess.hint_list(sparse)
    assert '分支：未知' in sparse_hints[0]
    assert sparse_hints[1].endswith('…')
    assert sparse_hints[2] == '名称：？？（0 个字）'


def test_check_guess():
    amiya = operators.find_operators('阿米娅')[0]
    assert guess.check_guess(amiya, '阿米娅') is True
    assert guess.check_guess(amiya, 'Amiya') is True
    assert guess.check_guess(amiya, 'amiya') is True
    assert guess.check_guess(amiya, ' char_002_amiya ') is True
    assert guess.check_guess(amiya, '银灰') is False
    assert guess.check_guess(amiya, '阿米') is False
    assert guess.check_guess(amiya, '') is False
    assert guess.check_guess(amiya, '   ') is False


def test_identify_operator():
    amiya = operators.find_operators('阿米娅')[0]
    assert guess.identify_operator('阿米娅') is amiya
    assert guess.identify_operator('Amiya') is amiya
    assert guess.identify_operator('AMIYA') is amiya
    assert guess.identify_operator('char_002_amiya') is amiya
    assert guess.identify_operator('阿米') is None
    assert guess.identify_operator('不存在') is None
    assert guess.identify_operator('') is None
    assert guess.identify_operator('   ') is None


def test_compare_guess_directions_and_matches():
    answer = {
        'name': '阿米娅',
        'rarity': 5,
        'profession': '术师',
        'sub_profession': '中坚术师',
        'position': '远程位',
        'camp': '罗德岛',
        'stats': {'atk': 600, 'hp': 1480},
    }

    higher = {
        'name': '银灰',
        'rarity': 6,
        'profession': '近卫',
        'sub_profession': '领主',
        'position': '近战位',
        'camp': '喀兰贸易',
        'stats': {'atk': 800, 'hp': 2000},
    }
    text = guess.compare_guess(answer, higher)
    assert text.startswith('不是【银灰】：')
    assert '答案星级更低' in text
    assert '答案伤害更低' in text
    assert '答案血量更低' in text
    assert '分支不同' in text
    assert '职业' not in text
    assert '位置不同' in text
    assert '阵营不同' in text

    lower = {
        'name': '米格鲁',
        'rarity': 3,
        'profession': '重装',
        'sub_profession': '中坚术师',
        'position': '近战位',
        'camp': '罗德岛',
        'stats': {'atk': 400, 'hp': 1000},
    }
    text = guess.compare_guess(answer, lower)
    assert '答案星级更高' in text
    assert '答案伤害更高' in text
    assert '答案血量更高' in text
    assert '分支相同' in text
    assert '阵营相同' in text

    same = {
        'name': '艾雅法拉',
        'rarity': 5,
        'profession': '术师',
        'sub_profession': '中坚术师',
        'position': '远程位',
        'camp': '罗德岛',
        'stats': {'atk': 600, 'hp': 1480},
    }
    text = guess.compare_guess(answer, same)
    assert '星级相同' in text
    assert '伤害相同' in text
    assert '血量相同' in text
    assert '分支相同' in text
    assert '位置相同' in text
    assert '阵营相同' in text

    sparse = {
        'char_id': 'char_x',
        'rarity': 5,
        'profession': '术师',
        'sub_profession': '中坚术师',
        'stats': {'atk': 600, 'hp': 1480},
    }
    text = guess.compare_guess(answer, sparse)
    assert text.startswith('不是【char_x】：星级相同，伤害相同，血量相同，分支相同')
    assert '答案伤害更高' in guess.compare_guess(answer, {'stats': {'atk': 'bad'}})
    assert '答案血量更低' in guess.compare_guess(answer, {'stats': {'hp': 9999}})

    unnamed = {'rarity': 5, 'profession': '近卫'}
    unnamed_text = guess.compare_guess(answer, unnamed)
    assert unnamed_text.startswith('不是【未知】：')
    assert '分支' not in unnamed_text
