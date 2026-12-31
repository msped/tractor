import { formatDuration } from './formatDuration';

const SECOND = 1000, MINUTE = 60 * SECOND, HOUR = 60 * MINUTE, DAY = 24 * HOUR;

describe('formatDuration', () => {
    [
        [0, '0s'],
        [59 * SECOND + 999, '59s'],
        [MINUTE, '1m 0s'],
        [59 * MINUTE + 59 * SECOND, '59m 59s'],
        [2 * HOUR + 5 * MINUTE + 30 * SECOND, '2h 5m'],
        [DAY + 3 * HOUR, '1d 3h'],
        [-5 * SECOND, '0s'],
    ].forEach(([milliseconds, expected]) => {
        it(`gives ${milliseconds} milliseconds as "${expected}"`, () => {
            expect(formatDuration(milliseconds)).to.equal(expected);
        });
    });
});
