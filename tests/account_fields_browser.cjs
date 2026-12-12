const assert = require('node:assert/strict');
const {chromium} = require('playwright');

function luminance(rgb) {
  const [r, g, b] = rgb.match(/\d+/g).slice(0, 3).map(n => Number(n) / 255)
    .map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

async function checkContrast(input) {
  const {fill, surface, stroke} = await input.evaluate(el => ({
    fill: getComputedStyle(el).webkitTextFillColor,
    surface: getComputedStyle(el).backgroundColor,
    stroke: getComputedStyle(el.parentElement.querySelector('svg')).stroke,
  }));
  assert.match(surface, /^rgb\(/, 'Password fill must be opaque');
  for (const color of [fill, stroke]) {
    const [lo, hi] = [luminance(color), luminance(surface)].sort((a, b) => a - b);
    assert.ok((hi + 0.05) / (lo + 0.05) >= 4.5, color + ' has low contrast on ' + surface);
  }
}

(async () => {
  const browser = await chromium.launch({headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    await page.goto('http://127.0.0.1:8784/signup');
    const email = page.locator('input[type="email"]');
    await email.fill('creator@domain');
    assert.equal(await email.evaluate(e => e.checkValidity()), false);
    await email.fill('creator@example.test');
    assert.equal(await email.evaluate(e => e.checkValidity()), true);
    const passwords = page.locator('input[autocomplete="new-password"]');
    assert.equal(await passwords.count(), 2);
    await passwords.nth(0).fill('synthetic-only-123');
    await passwords.nth(1).fill('different-only-123');
    assert.equal(await passwords.nth(1).evaluate(e => e.checkValidity()), false);
    await passwords.nth(1).fill('synthetic-only-123');
    assert.equal(await passwords.nth(1).evaluate(e => e.checkValidity()), true);
    for (const colorScheme of ['light', 'dark']) {
      await page.emulateMedia({colorScheme});
      for (const i of [0, 1]) {
        const field = passwords.nth(i);
        const visibility = page.locator('.password-visibility').nth(i);
        await checkContrast(field);
        await visibility.click();
        assert.equal(await field.getAttribute('type'), 'text');
        assert.equal(await passwords.nth(1-i).getAttribute('type'), 'password');
        assert.equal(await field.inputValue(), 'synthetic-only-123');
        await checkContrast(field);
        await visibility.click();
        assert.equal(await field.getAttribute('type'), 'password');
      }
    }
    assert.match(await page.locator('.password-guidance').innerText(), /✓ 10–256 characters · ✓ Passwords match/);
    assert.equal(await page.locator('body').evaluate(e => e.scrollWidth > window.innerWidth), false);
    console.log('Account fields: complete email, separate visibility, matching passwords and mobile layout passed.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
