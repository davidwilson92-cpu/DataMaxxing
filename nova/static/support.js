(() => {
  const form = document.getElementById('support-form');
  if (!form || !window.crypto?.randomUUID) return;
  const field = id => document.getElementById('support-' + id);
  const question = form.elements.question;
  const topic = form.elements.category;
  const box = form.querySelector('fieldset');
  const answer = field('result');
  const status = field('status');
  let requestID = crypto.randomUUID();
  function setReview(show) {
    field('start').hidden = question.readOnly = topic.disabled = show;
    field('review').hidden = !show;
    if (show) field('send').focus();
    else question.focus();
  }
  function valid() {
    question.setCustomValidity(question.value.trim().length < 4 ? 'Enter at least four characters.' : '');
    return form.reportValidity();
  }
  form.addEventListener('input', () => {
    question.setCustomValidity('');
    status.textContent = '';
    answer.textContent = '';
    answer.hidden = true;
    requestID = crypto.randomUUID();
  });
  field('person').onclick = () => { if (valid()) setReview(true); };
  field('edit').onclick = () => { status.textContent = ''; setReview(false); };
  async function submit(send) {
    if (box.disabled || box.hidden || send !== question.readOnly || !valid()) return;
    const body = {question: question.value.trim(), category: topic.value, account_id: Number(form.dataset.owner)};
    if (send) Object.assign(body, {confirmed: true, request_id: requestID});
    else body.use_ai = form.dataset.ai === 'yes';
    box.disabled = true;
    status.textContent = send ? 'Sending…' : 'Checking the guide…';
    try {
      const response = await fetch(send ? '/api/support/requests' : '/api/support/ask', {
        method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
      });
      const result = await response.json();
      if (!response.ok && typeof result.detail === 'string') {
        status.textContent = result.detail;
      } else if (response.ok && send && result.sent && result.reference) {
        box.hidden = true;
        status.textContent = 'Sent to Zova support. Reference ' + result.reference + '. Look for a reply at your account email.';
      } else if (response.ok && !send && result.answer) {
        status.textContent = '';
        answer.textContent = result.answer;
        answer.hidden = false;
      } else throw new Error();
    } catch {
      status.textContent = send ? 'Sending could not be confirmed. Retry this message or email support directly.' :
        'The guide is unavailable. Contact a person or email support directly.';
    } finally { box.disabled = false; }
  }
  form.onsubmit = event => { event.preventDefault(); submit(false); };
  field('send').onclick = () => submit(true);
  form.hidden = false;
})();
