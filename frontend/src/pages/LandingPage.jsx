import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { BrandMark, Icon } from '../components/landing/LandingIcons';
import { ConversationDemo, KnowledgePreview, ProductShowcase } from '../components/landing/ProductPreviews';
import { features, industries, navigation, plans, questions, steps } from '../components/landing/landingContent';
import './landing.css';

function Brand() {
  return <a className="lp-brand" href="#top"><BrandMark /><span>Agentify</span></a>;
}

function GetStarted({ className = '' }) {
  return <Link className={`lp-button lp-button-primary ${className}`} to="/register">Get Started</Link>;
}

function SectionHeading({ label, title, description, centered = false }) {
  return (
    <header className={`lp-section-heading ${centered ? 'lp-centered' : ''}`}>
      <span className="lp-eyebrow"><Icon name="sparkle" size={15} /> {label}</span>
      <h2>{title}</h2>
      {description && <p>{description}</p>}
    </header>
  );
}

function Navigation() {
  const [open, setOpen] = useState(false);
  const toggle = useRef(null);

  function handleEscape(event) {
    if (event.key === 'Escape' && open) {
      setOpen(false);
      toggle.current?.focus();
    }
  }

  return (
    <header className="lp-header" onKeyDown={handleEscape}>
      <div className="lp-container lp-nav-bar">
        <Brand />
        <button type="button" ref={toggle} className="lp-menu-button" aria-label={open ? 'Close menu' : 'Open menu'}
          aria-expanded={open} aria-controls="lp-navigation" onClick={() => setOpen(!open)}>
          <Icon name={open ? 'close' : 'menu'} size={23} />
        </button>
        <nav className={`lp-navigation ${open ? 'lp-navigation-open' : ''}`} id="lp-navigation" aria-label="Main navigation" onClick={(event) => {
          if (event.target.closest('a')) setOpen(false);
        }}>
          <div className="lp-nav-links">
            {navigation.map(([label, href]) => <a key={label} href={href}>{label}</a>)}
          </div>
          <div className="lp-nav-actions"><Link to="/login">Login</Link><GetStarted /></div>
        </nav>
      </div>
    </header>
  );
}

function Hero() {
  return (
    <div className="lp-hero-band">
      <section className="lp-container lp-hero" aria-labelledby="lp-title">
        <div className="lp-hero-copy">
          <span className="lp-eyebrow"><Icon name="sparkle" size={15} /> AI agents for your business</span>
          <h1 id="lp-title">Your Business Deserves <em>More Than a Chatbot.</em></h1>
          <p>Create intelligent AI agents that understand your business, answer customer questions, and take action — all from one platform.</p>
          <div className="lp-hero-actions">
            <GetStarted />
            <a className="lp-button lp-button-outline" href="#product"><Icon name="play" size={16} /> Explore Platform</a>
          </div>
        </div>
        <div className="lp-hero-art">
          <div className="lp-orbit" aria-hidden="true" />
          <div className="lp-hero-tools" aria-hidden="true">
            <span><Icon name="globe" size={19} /> Website chat</span>
            <span><Icon name="book" size={19} /> Business knowledge</span>
            <span><Icon name="bolt" size={19} /> Agent actions</span>
          </div>
          <ConversationDemo />
        </div>
      </section>
      <section className="lp-container lp-value" aria-labelledby="lp-value-title">
        <h2 id="lp-value-title">Instant assistance for your customers</h2>
        <ul>
          <li><Icon name="chat" /> Automate routine questions</li>
          <li><Icon name="clock" /> Help customers around the clock</li>
          <li><Icon name="bolt" /> Complete tasks in chat</li>
        </ul>
      </section>
    </div>
  );
}

function Features() {
  const [knowledge, ...otherFeatures] = features;
  return (
    <section id="features" className="lp-section lp-features">
      <div className="lp-container lp-feature-layout">
        <SectionHeading label="Platform features" title="Everything you need to build a smarter agent."
          description="Give your agent the knowledge, context, and tools to handle real customer requests." />
        <div className="lp-feature-content">
          <article className="lp-feature-lead">
            <div>
              <span className="lp-icon-tile"><Icon name={knowledge.icon} /></span>
              <h3>{knowledge.title}</h3><p>{knowledge.description}</p>
            </div>
            <KnowledgePreview />
          </article>
          <div className="lp-feature-list">
            {otherFeatures.map(({ icon, title, description }) => (
              <article key={title}>
                <span className="lp-icon-tile"><Icon name={icon} size={18} /></span>
                <div><h3>{title}</h3><p>{description}</p></div>
              </article>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

function Industries() {
  const [active, setActive] = useState(industries[0].id);
  const selected = industries.find(({ id }) => id === active);

  useEffect(() => {
    function selectLinkedIndustry() {
      const linked = industries.find(({ id }) => window.location.hash === `#solution-${id}`);
      if (linked) setActive(linked.id);
    }

    selectLinkedIndustry();
    window.addEventListener('hashchange', selectLinkedIndustry);
    return () => window.removeEventListener('hashchange', selectLinkedIndustry);
  }, []);

  return (
    <section id="solutions" className="lp-section lp-industries">
      <div className="lp-container">
        <div className="lp-industry-intro">
          <SectionHeading label="Industry solutions" title="Fits the way you work."
            description="Build an assistant around the questions and tasks your customers bring you every day." />
          <GetStarted />
        </div>
        <div className="lp-industry-grid" role="group" aria-label="Explore industries">
          {industries.map(({ id, image, icon, title }) => (
            <button key={id} id={`solution-${id}`} type="button" className={image ? 'lp-industry-card' : 'lp-industry-card lp-industry-service'}
              aria-pressed={id === active} aria-controls="lp-industry-example" onClick={() => setActive(id)}>
              {image && <img src={image} width="560" height="420" loading="lazy" decoding="async" alt="" />}
              <span><Icon name={icon} size={22} />{title}</span>
            </button>
          ))}
        </div>
        <p id="lp-industry-example" className="lp-industry-example" aria-live="polite">
          <strong>{selected.title}</strong> <span>{selected.description}</span>
        </p>
      </div>
    </section>
  );
}

const footerGroups = [
  { heading: 'Product', links: [['How it works', '#how-it-works'], ['Features', '#features'], ['Product walkthrough', '#product'], ['Pricing', '#pricing']] },
  { heading: 'Solutions', links: industries.map(({ title, id }) => [title, `#solution-${id}`]) },
  { heading: 'Resources', links: [['FAQ', '#faq'], ['Login', '/login']] },
];

const footerDetails = {
  'Privacy policy': 'The privacy policy will appear here when it’s available.',
  'Terms of service': 'The terms of service will appear here when they’re available.',
  'Contact': 'A contact address will appear here when it’s available.',
  'Social links': 'Official social profiles will appear here when they’re available.',
};

function Footer() {
  const [detail, setDetail] = useState(null);
  const dialog = useRef(null);

  function showDetail(title) {
    setDetail(title);
    dialog.current.showModal();
  }

  return (
    <footer className="lp-footer">
      <div className="lp-container">
        <div className="lp-footer-grid">
          <div className="lp-footer-brand"><Brand /><p>AI agents that know your business.</p></div>
          {footerGroups.map(({ heading, links }) => (
            <div key={heading}>
              <h2>{heading}</h2>
              {links.map(([label, href]) => href.startsWith('/')
                ? <Link key={label} to={href}>{label}</Link>
                : <a key={label} href={href}>{label}</a>)}
            </div>
          ))}
          <div>
            <h2>Company</h2>
            {Object.keys(footerDetails).map((label) => (
              <button type="button" key={label} onClick={() => showDetail(label)}>{label}</button>
            ))}
          </div>
        </div>
        <div className="lp-footer-bottom">© {new Date().getFullYear()} Agentify</div>
      </div>
      <dialog ref={dialog} className="lp-dialog" aria-labelledby="lp-dialog-title">
        <h2 id="lp-dialog-title">{detail}</h2>
        <p>{footerDetails[detail]}</p>
        <form method="dialog"><button className="lp-button lp-button-primary">Close</button></form>
      </dialog>
    </footer>
  );
}

export default function LandingPage() {
  useEffect(() => {
    const previousTitle = document.title;
    document.title = 'Agentify | AI Agents for Your Business';
    const target = document.getElementById(window.location.hash.slice(1));
    target?.scrollIntoView();
    return () => { document.title = previousTitle; };
  }, []);

  return (
    <div className="lp" id="top">
      <a className="lp-skip" href="#main-content">Skip to content</a>
      <Navigation />
      <main id="main-content" tabIndex={-1}>
        <Hero />
        <section id="how-it-works" className="lp-section lp-how">
          <div className="lp-container">
            <SectionHeading label="How it works" title="From business knowledge to live agent." centered />
            <ol className="lp-steps">
              {steps.map(({ icon, title, description }, index) => (
                <li key={title}>
                  <span className="lp-step-icon"><Icon name={icon} size={25} /><span>{index + 1}</span></span>
                  <h3>{title}</h3><p>{description}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>
        <Features />
        <Industries />
        <ProductShowcase />
        <section id="pricing" className="lp-section lp-pricing">
          <div className="lp-container">
            <SectionHeading label="Pricing" title="A plan for every stage."
              description="Explore the planned tiers. Pricing and plan details are coming soon." centered />
            <div className="lp-plans">
              {plans.map(({ name, description }) => (
                <article key={name}><h3>{name}</h3><p>{description}</p></article>
              ))}
            </div>
            <div className="lp-pricing-action"><GetStarted /></div>
          </div>
        </section>
        <section id="faq" className="lp-section lp-faq">
          <div className="lp-container lp-faq-layout">
            <SectionHeading label="Resources" title="Frequently asked questions." />
            <div className="lp-questions">
              {questions.map(([question, answer]) => (
                <details key={question}>
                  <summary>{question}<span><Icon name="plus" size={17} /><Icon name="minus" size={17} /></span></summary>
                  <p>{answer}</p>
                </details>
              ))}
            </div>
          </div>
        </section>
        <section className="lp-container lp-cta">
          <div><h2>Let Your Business Work Smarter.</h2><p>Build your first AI agent and transform the way your business serves customers.</p></div>
          <GetStarted />
        </section>
      </main>
      <Footer />
    </div>
  );
}
