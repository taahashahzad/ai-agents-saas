import { useState } from 'react';
import { BrandMark, Icon } from './LandingIcons';
import { conversations, showcase } from './landingContent';

function AgentAvatar() {
  return <span className="lp-agent-avatar"><BrandMark /></span>;
}

function ActionResult({ conversation }) {
  return (
    <div className="lp-action-result">
      <span className="lp-action-icon"><Icon name={conversation.icon} size={18} /></span>
      <div><strong>{conversation.action}</strong><small>{conversation.detail}</small></div>
      <span className="lp-action-check"><Icon name="check" size={16} /></span>
    </div>
  );
}

export function ConversationDemo({ compact = false }) {
  const [active, setActive] = useState(0);
  const conversation = conversations[active];

  return (
    <div className={compact ? 'lp-chat lp-chat-compact' : 'lp-chat'}>
      <div className="lp-chat-header">
        <AgentAvatar />
        <div>
          <strong>{conversation.business}</strong>
          <small><span /> AI assistant</small>
        </div>
        <span className="lp-chat-preview">Example chat</span>
      </div>
      <div className="lp-chat-body" aria-live="polite">
        <div className="lp-chat-messages" key={active}>
          <p className="lp-bubble lp-bubble-customer">{conversation.question}</p>
          <div className="lp-chat-reply">
            <AgentAvatar />
            <p className="lp-bubble">{conversation.answer}</p>
          </div>
          <ActionResult conversation={conversation} />
        </div>
      </div>
      <div className="lp-chat-prompts" aria-label="Example questions" role="group">
        <span>Try an example</span>
        {conversations.map(({ label }, index) => (
          <button key={label} type="button" aria-pressed={index === active} onClick={() => setActive(index)}>{label}</button>
        ))}
      </div>
    </div>
  );
}

export function KnowledgePreview() {
  return (
    <div className="lp-document-list">
      {['Seasonal menu.pdf', 'Opening hours', 'Reservation policy.pdf'].map((name) => (
        <div className="lp-document" key={name}>
          <span className="lp-icon-tile"><Icon name="file" size={17} /></span>
          <strong>{name}</strong>
          <span className="lp-document-ready"><Icon name="check" size={14} /> Ready</span>
        </div>
      ))}
    </div>
  );
}

function SetupPreview() {
  return (
    <dl className="lp-mock-fields">
      <div><dt>Agent name</dt><dd>The Corner Table assistant</dd></div>
      <div><dt>Tone</dt><dd>Friendly and professional</dd></div>
      <div><dt>Instructions</dt><dd>Help guests explore the menu and reserve a table. Consult the restaurant’s knowledge base before answering.</dd></div>
    </dl>
  );
}

function ActionsPreview() {
  return (
    <div className="lp-mock-actions">
      <div><Icon name="calendar" size={20} /><strong>Table reservations</strong><span>Enabled</span></div>
      <p>The agent found an available table and entered the guest count and time.</p>
      <ActionResult conversation={conversations[0]} />
    </div>
  );
}

const previews = { setup: SetupPreview, knowledge: KnowledgePreview, website: ConversationDemo, actions: ActionsPreview };

export function ProductShowcase() {
  const [active, setActive] = useState(showcase[0].id);
  const example = showcase.find(({ id }) => id === active);
  const Preview = previews[active];

  return (
    <section id="product" className="lp-section lp-product">
      <div className="lp-container">
        <header className="lp-section-heading lp-centered">
          <span className="lp-eyebrow"><Icon name="sparkle" size={15} /> Product walkthrough</span>
          <h2>Meet your agent workspace.</h2>
          <p>See how knowledge, configuration, and conversations come together.</p>
        </header>
        <div className="lp-workspace">
          <div className="lp-workspace-copy">
            <div className="lp-workspace-options" role="group" aria-label="Product examples">
              {showcase.map(({ id, icon, label }) => (
                <button type="button" key={id} aria-pressed={id === active} aria-controls="lp-workspace-example" onClick={() => setActive(id)}>
                  <Icon name={icon} size={18} /> {label}
                </button>
              ))}
            </div>
            <div className="lp-workspace-caption" aria-live="polite">
              <h3>{example.title}</h3>
              <p>{example.description}</p>
            </div>
          </div>
          <div className="lp-workspace-preview" id="lp-workspace-example">
            <div className="lp-preview-header">
              <span><BrandMark /> {example.label}</span>
              <small>Example workspace</small>
            </div>
            <div className="lp-preview-body" key={active}><Preview compact /></div>
          </div>
        </div>
      </div>
    </section>
  );
}
