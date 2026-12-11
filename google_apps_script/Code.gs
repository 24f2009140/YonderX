/**
 * YonderX Google Forms -> Gmail Task Dispatch (Apps Script)
 *
 * Required Script Properties (Project Settings -> Script Properties):
 *   YONDERX_OWNER_EMAIL  : Verified Google account email allowed to submit tasks
 *   YONDERX_INBOX_EMAIL  : Dedicated YonderX Gmail inbox address (recipient)
 *   YONDERX_HMAC_SECRET  : Shared HMAC-SHA256 secret (must match Local Agent config)
 *
 * NEVER hardcode secrets or email addresses in this file.
 */

var PROTOCOL_VERSION = 'YONDERX_TASK_V1';

function onFormSubmit(e) {
  var props = PropertiesService.getScriptProperties();
  var ownerEmail = (props.getProperty('YONDERX_OWNER_EMAIL') || '').trim().toLowerCase();
  var inboxEmail = (props.getProperty('YONDERX_INBOX_EMAIL') || '').trim();
  var hmacSecret = props.getProperty('YONDERX_HMAC_SECRET') || '';

  if (!ownerEmail || !inboxEmail || !hmacSecret) {
    console.error('YonderX configuration error: missing required Script Properties.');
    return;
  }

  if (!e || !e.response) {
    console.error('YonderX error: missing form response event.');
    return;
  }

  // Independently verify respondent identity from Google Forms (requires "Collect email addresses: Verified")
  var respondentEmail = (e.response.getRespondentEmail() || '').trim().toLowerCase();
  if (!respondentEmail || respondentEmail !== ownerEmail) {
    console.warn('YonderX rejected unauthorized form submission.');
    return;
  }

  var answers = extractAnswers_(e.response);

  var title = (answers['Task Title'] || '').trim();
  var description = (answers['Task Description'] || '').trim();
  var device = (answers['Device'] || '').trim();
  var project = (answers['Project'] || '').trim();
  var agent = (answers['Agent'] || 'Antigravity').trim();
  var model = (answers['Model'] || '').trim() || null;
  var effort = (answers['Reasoning Effort'] || '').trim().toLowerCase() || null;
  var mode = (answers['Execution Mode'] || 'plan').trim().toLowerCase();
  var priority = (answers['Priority'] || 'normal').trim().toLowerCase();

  if (!title || !description || !device || !project) {
    console.error('YonderX error: missing required form fields.');
    return;
  }

  // Generate UUID and UTC timestamp server-side in Apps Script (never from form input)
  var taskId = Utilities.getUuid();
  var submittedAt = new Date().toISOString();

  var payloadObj = {
    protocol: PROTOCOL_VERSION,
    task_id: taskId,
    submitted_at: submittedAt,
    requester: respondentEmail,
    task: {
      title: title,
      description: description,
      device: device,
      project: project,
      agent: agent,
      model: model,
      effort: effort,
      mode: mode,
      priority: priority
    }
  };

  // Serialize once and sign exact UTF-8 payload bytes
  var payloadStr = JSON.stringify(payloadObj);
  var sigBytes = Utilities.computeHmacSha256Signature(
    payloadStr,
    hmacSecret,
    Utilities.Charset.UTF_8
  );
  var signatureB64 = Utilities.base64Encode(sigBytes);

  var subject = '[YONDERX_TASK] ' + title;
  var body = [
    PROTOCOL_VERSION,
    'PAYLOAD:',
    payloadStr,
    'SIGNATURE:',
    signatureB64,
    'END_YONDERX_TASK'
  ].join('\n');

  // Always send to fixed Script Property inboxEmail (never from form input)
  MailApp.sendEmail({
    to: inboxEmail,
    subject: subject,
    body: body
  });

  console.info('YonderX dispatched task ' + taskId);
}

function extractAnswers_(formResponse) {
  var map = {};
  var itemResponses = formResponse.getItemResponses();
  for (var i = 0; i < itemResponses.length; i++) {
    var item = itemResponses[i];
    var key = item.getItem().getTitle();
    var val = item.getResponse();
    map[key] = Array.isArray(val) ? val.join(', ') : String(val || '');
  }
  return map;
}
