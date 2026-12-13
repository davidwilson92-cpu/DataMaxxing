(() => {
  const element = key => document.getElementById('support-' + key);
  const form = element('form');
  if (!form) return;
  if (!window.crypto?.randomUUID) {
    element('limited').hidden = false;
    return;
  }
  const owner = Number(form.dataset.owner);
  const question = element('question');
  const category = element('category');
  const box = form.querySelector('fieldset');
  const status = element('status');
  const history = element('history');
  const historyState = element('history-state');
  const list = element('list');
  const inbox = document.querySelector('.support-direct a').href;
  const endpoint = '/api/support/requests';
  let requestID = crypto.randomUUID();
  let lastTopic = '';
  let previousTopic = '';
  let historyVersion = 0;

  // A restored tab must revalidate the current sign-in before showing previous cases.
  window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });

  class SupportError extends Error {}
  async function request(url, payload) {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 35000);
    try {
      const options = {signal: abort.signal, cache: 'no-store'};
      if (payload) {
        options.method = 'POST';
        options.headers = {'Content-Type': 'application/json'};
        options.body = JSON.stringify({...payload, account_id: owner});
      }
      const response = await fetch(url, options);
      if (response.status === 401) throw new SupportError('Your session ended. Sign in again or email us directly.');
      const result = await response.json();
      if (!response.ok) {
        if (typeof result.detail === 'string') throw new SupportError(result.detail);
        throw new Error();
      }
      return result;
    } finally { clearTimeout(timer); }
  }

  function updateQuestion() {
    question.setCustomValidity('');
    status.textContent = '';
    element('feedback').textContent = '';
    element('result').hidden = element('follow').hidden = true;
    element('ask').hidden = false;
    element('new').hidden = !previousTopic;
    element('examples').hidden = Boolean(question.value.trim()) || Boolean(previousTopic);
    lastTopic = '';
    requestID = crypto.randomUUID();
  }
  function review(show) {
    element('compose').hidden = show;
    element('review').hidden = !show;
    status.textContent = '';
    if (show) {
      element('review-category').textContent = category.value;
      element('review-text').textContent = question.value.trim();
      element('review-heading').focus();
    } else question.focus();
  }
  function valid() {
    question.setCustomValidity(question.value.trim().length < 4 ? 'Enter at least four characters so we can help.' : '');
    return form.reportValidity();
  }
  function reset(follow) {
    previousTopic = follow ? lastTopic : '';
    question.value = '';
    updateQuestion();
    element('another').hidden = true;
    box.hidden = false;
    review(false);
    if (follow) status.textContent = 'Ask about the same guide topic. Only your new message will be sent if you contact a person.';
  }
  question.oninput = updateQuestion;
  category.onchange = () => { previousTopic = ''; updateQuestion(); };
  element('person').onclick = () => { if (valid()) review(true); };
  element('edit').onclick = () => review(false);
  element('another').onclick = element('new').onclick = () => reset(false);
  element('follow').onclick = () => reset(true);
  for (const button of element('examples').querySelectorAll('button')) {
    button.onclick = () => {
      category.value = button.dataset.category;
      question.value = button.textContent;
      previousTopic = '';
      updateQuestion();
      element('ask').focus();
    };
  }
  async function rate(helpful) {
    const rated = lastTopic;
    const id = requestID;
    if (!rated || element('rating').hidden) return;
    element('rating').hidden = true;
    const next = helpful ? 'Thanks for the feedback.' : 'Choose Contact a person below to get more help.';
    element('feedback').textContent = next;
    element(helpful ? 'follow' : 'person').focus();
    try {
      await request('/api/support/feedback', {topic: rated, helpful});
    } catch {
      if (id === requestID) element('feedback').textContent = 'Rating unavailable. You can still contact a person.';
    }
  }
  element('yes').onclick = () => rate(true);
  element('no').onclick = () => rate(false);

  async function submit(send) {
    if (box.disabled || box.hidden || send === element('review').hidden || !valid()) return;
    const body = {question: question.value.trim(), category: category.value};
    const context = send ? lastTopic || previousTopic : previousTopic;
    if (context) body.previous_topic = context;
    if (send) Object.assign(body, {confirmed: true, request_id: requestID, ticket_version: 1});
    else body.use_ai = form.dataset.ai === 'yes';
    box.disabled = true;
    status.textContent = send ? 'Saving your request…' : 'Checking the guide…';
    let focus = status;
    try {
      const result = await request(send ? endpoint : '/api/support/ask', body);
      if (send) {
        if (!result.reference || typeof result.sent !== 'boolean') throw new Error();
        box.hidden = true;
        const note = result.sent ? 'A reply will go to your account email.' :
          'Email delivery is unconfirmed. Check My requests or follow up by email with this reference.';
        status.textContent = 'Request saved · ' + result.reference + '. ' + (result.notice || note);
        element('another').hidden = false;
        if (history.open) loadHistory();
      } else {
        if (!result.answer) throw new Error();
        lastTopic = result.handoff ? '' : result.topic || '';
        element('heading').textContent = result.handoff ? 'A person can help' : 'Zova guide';
        element('answer').textContent = result.answer;
        element('unsent').hidden = result.handoff !== true || result.topic === 'human';
        element('rating').hidden = element('follow').hidden = !lastTopic;
        element('result').hidden = element('new').hidden = false;
        element('ask').hidden = true;
        status.textContent = '';
        focus = element('result');
      }
    } catch (error) {
      status.textContent = error instanceof SupportError ? error.message : send ?
        'We could not confirm receipt. Check My requests before retrying this message or email support directly.' :
        'The guide is unavailable. Contact a person or email support directly.';
    } finally {
      box.disabled = false;
      focus.focus();
    }
  }
  form.onsubmit = event => { event.preventDefault(); submit(false); };
  element('send').onclick = () => submit(true);

  function row(entry) {
    const item = document.createElement('li');
    const title = document.createElement('strong');
    const detail = document.createElement('p');
    const actions = document.createElement('div');
    const follow = document.createElement('a');
    const change = document.createElement('button');
    title.textContent = entry.category + ' · ' + entry.reference + ' · ' + entry.status;
    const when = new Date(entry.updated);
    detail.textContent = [entry.notice, Number.isFinite(when.getTime()) ? 'Updated ' + when.toLocaleString() : ''].filter(Boolean).join(' ');
    follow.href = inbox + '?subject=' + encodeURIComponent('Follow-up ' + entry.reference);
    follow.textContent = 'Follow up by email';
    follow.setAttribute('aria-label', follow.textContent + ' for ' + entry.reference);
    const reopen = entry.status === 'Resolved';
    change.type = 'button';
    change.textContent = reopen ? 'Reopen' : 'Mark resolved';
    change.setAttribute('aria-label', change.textContent + ' ' + entry.reference);
    change.onclick = async () => {
      change.disabled = true;
      const version = ++historyVersion;
      historyState.textContent = 'Updating request…';
      try {
        await request(endpoint + '/' + encodeURIComponent(entry.reference) + '/status', {status: reopen ? 'Open' : 'Resolved'});
        if (version === historyVersion) {
          if (box.hidden && status.textContent.includes(entry.reference)) status.textContent = 'Request saved · ' + entry.reference + '. See My requests for its current status.';
          element('refresh').focus();
          await loadHistory('Status updated. This does not send another email. To add details, follow up by email.');
        }
      } catch (error) {
        if (version === historyVersion) {
          historyState.textContent = error instanceof SupportError ? error.message : 'Update unconfirmed. Refresh to check the status.';
        }
      } finally { change.disabled = false; }
    };
    actions.className = 'support-actions';
    actions.append(follow, change);
    item.append(title, detail, actions);
    return item;
  }
  async function loadHistory(notice) {
    const version = ++historyVersion;
    historyState.textContent = 'Checking your requests…';
    element('refresh').disabled = true;
    list.replaceChildren();
    try {
      const result = await request(endpoint + '?account_id=' + owner);
      if (version !== historyVersion) return;
      if (result.account_id !== owner || !Array.isArray(result.requests)) throw new Error();
      list.replaceChildren(...result.requests.map(row));
      historyState.textContent = notice || (result.requests.length ? 'Recent requests, newest first. Replies go to your account email.' : 'No recent requests from this account.');
    } catch (error) {
      if (version === historyVersion) historyState.textContent = error instanceof SupportError ? error.message : 'Requests unavailable. Refresh or email support directly.';
    } finally {
      if (version === historyVersion) element('refresh').disabled = false;
    }
  }
  history.ontoggle = () => { if (history.open) loadHistory(); };
  element('refresh').onclick = () => loadHistory();
  const params = new URLSearchParams(location.search);
  const preset = params.get('topic');
  if (Array.from(category.options).some(option => option.value === preset)) category.value = preset;
  // Only use known examples. Keep private content and error details out of links.
  const issue = params.get('issue');
  if (issue === 'saving' || issue === 'campaign') {
    question.value = issue === 'saving' ? 'My Studio changes did not save. ' : 'I need help with a campaign. ';
    updateQuestion();
  }
  form.hidden = history.hidden = false;
})();
