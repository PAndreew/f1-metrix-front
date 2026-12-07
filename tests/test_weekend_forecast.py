import copy
import unittest
from scripts.weekend_forecast import backtest


def weekend(day):
    return dict(date=f'2025-03-{day:02d}', baselineThrough='2025-02-28',
                entrants=[dict(driver=d, team=d, strength=0, grid=g, qualifying=q)
                          for d, g, q in zip('abcd', [2, 1, 4, 3], range(1, 5))],
                outcome=dict(order=list('abcd'), retired=['d']))


class WeekendForecastTest(unittest.TestCase):
    def test_outcome_does_not_change_own_forecast(self):
        races = [weekend(1), weekend(8)]
        original = backtest(races)['races'][-1]
        races[1]['outcome']['order'].reverse()
        other = backtest(races)['races'][-1]
        for model in original['models']:
            self.assertEqual(original['models'][model]['drivers'], other['models'][model]['drivers'])
        self.assertGreater(original['retirementRisk']['d'], original['retirementRisk']['a'])

    def test_qualifying_is_incremental(self):
        races = [weekend(1), weekend(8)]
        changed = copy.deepcopy(races)
        changed[1]['entrants'][0]['qualifying'] = 2
        changed[1]['entrants'][1]['qualifying'] = 1
        a, b = [backtest(r)['races'][-1]['models'] for r in (races, changed)]
        self.assertEqual(a['gridAdjusted'], b['gridAdjusted'])
        self.assertNotEqual(a['gridAndQualifying'], b['gridAndQualifying'])

    def test_rejects_leaky_baseline(self):
        race = weekend(1)
        race['baselineThrough'] = race['date']
        with self.assertRaises(ValueError):
            backtest([race])
