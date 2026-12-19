"""Made-up files for measuring folder choice with the real model.

Each topic: (name, accepted folder words, [(filename, text), ...]). A folder is correct if it
contains one of the accepted words. `tune` and `test` were used to adjust the prompt and
thresholds. `final` was written before the last adjustment and run once, for the reported result.
"""

TOPICS = {
"tune": [
 ("ml", ["machine learning", "deep learning", "ml", "artificial intelligence", "ai"], [
  ("lecture_03.pptx", "Lecture 3: Neural networks. Backpropagation and the chain rule. Gradient descent and learning rate schedules. Vanishing gradients."),
  ("week7 slides final.pptx", "Convolutional networks for image classification. Pooling layers, ResNet skip connections, batch normalisation, ImageNet accuracy."),
  ("notes-transformers.pdf", "Self-attention computes query, key and value projections. Multi-head attention, positional encoding, pretraining and fine-tuning of language models.")]),
 ("insurance", ["insurance"], [
  ("scan_0042.pdf", "Certificate of cover. Policy number HX-22318. The insured is covered for hospitalisation up to the sum insured. Annual premium due 1 March. Exclusions apply."),
  ("renewal.pdf", "Motor insurance renewal notice. Third party cover, no claims bonus 35 percent, insured declared value, premium breakup."),
  ("term_plan.pdf", "Life cover illustration. Death benefit, nominee details, policy term 30 years, rider options, premium payment frequency.")]),
 ("recipes", ["recipe", "cooking", "food"], [
  ("grandma.txt", "Lentil soup. Ingredients: 1 cup red lentils, onion, cumin, turmeric. Simmer for 25 minutes and season with lemon."),
  ("sunday.docx", "Sourdough loaf. Feed the starter, autolyse flour and water, stretch and fold, proof overnight, bake in a Dutch oven."),
  ("IMG_2231.jpg", "Chocolate chip cookies. 200g butter, 2 eggs, 300g flour. Bake at 180C for 12 minutes. Makes 24.")]),
 ("tax", ["tax"], [
  ("form16.pdf", "Form 16. Certificate of tax deducted at source on salary. Assessment year 2025-26. Gross salary, deductions under chapter VI-A, total taxable income."),
  ("1040_draft.pdf", "U.S. Individual Income Tax Return. Filing status, adjusted gross income, standard deduction, refund."),
  ("council.pdf", "Property tax demand notice for the year. Assessed value, rebate for early payment, amount payable to the municipal corporation.")]),
 ("resumes", ["resume", "cv", "career", "job"], [
  ("asha_final_v3.pdf", "Asha Sharma. Software engineer. Work experience: Acme 2019-2024. Education: B.Tech. Skills: Python, Go. References on request."),
  ("cv-2025.docx", "Curriculum vitae. Objective: product design role. Portfolio, employment history, certifications, languages."),
  ("profile.pdf", "Daniel Reyes, registered nurse. Professional summary. Clinical experience, licences, education, volunteer work.")]),
 ("travel", ["travel", "trip", "flight", "vacation"], [
  ("booking.pdf", "Boarding pass. Flight AI 202 Delhi to London. Seat 23A. Gate closes 20 minutes before departure. Baggage allowance 25kg."),
  ("hotel.pdf", "Your reservation is confirmed. 3 nights in Lisbon, check-in 14 June, breakfast included, free cancellation until 10 June."),
  ("plan.txt", "Japan itinerary. Day 1 Tokyo, Asakusa and Ueno. Day 2 Hakone by train. Day 4 Kyoto temples. JR pass activation.")]),
 ("medical", ["medical", "health"], [
  ("report_8812.pdf", "Pathology laboratory report. Haemoglobin 13.2 g/dL, fasting glucose 92 mg/dL, lipid profile, reference range, sample collected."),
  ("rx.jpg", "Dr. Mehta clinic. Rx Amoxicillin 500mg three times a day for 5 days after food. Review after one week."),
  ("discharge.pdf", "Discharge summary. Admitted with acute appendicitis. Laparoscopic appendectomy performed. Condition at discharge stable. Follow-up advice.")]),
 ("legal", ["legal", "contract", "agreement"], [
  ("nda_signed.pdf", "Mutual non-disclosure agreement. The receiving party shall hold confidential information in strict confidence. Governing law and jurisdiction."),
  ("poa.pdf", "General power of attorney. Know all men by these presents that I hereby appoint my lawful attorney to act on my behalf."),
  ("notice.pdf", "Legal notice under instructions from my client. You are hereby called upon to comply within 15 days, failing which proceedings shall be initiated.")]),
 ("music", ["music", "guitar", "song"], [
  ("wonder.pdf", "Guitar tablature. Capo 2nd fret. Em7 G Dsus4 A7sus4. Strumming pattern down down up up down up. Verse and chorus."),
  ("scales.pdf", "Major scale fingerings for piano, both hands, two octaves. Practice with a metronome at 60 bpm. Arpeggios and cadences."),
  ("theory.txt", "Circle of fifths, key signatures, chord progressions ii-V-I, modes of the major scale, and interval ear training.")]),
 ("gym", ["fitness", "workout", "gym", "exercise", "health"], [
  ("plan_a.xlsx", "Push pull legs split. Bench press 5x5, squat 5x5, deadlift 3x5. Rest 3 minutes. Weekly progression 2.5 kg."),
  ("10k.pdf", "Ten week running plan for a 10K. Easy runs, tempo run, interval session, long run, rest day, weekly mileage."),
  ("stretch.docx", "Mobility routine. Hip flexor stretch 2x30 seconds, thoracic rotation, hamstring stretch, foam rolling after training.")]),
 ("realestate", ["property", "real estate", "rent", "lease", "housing", "home"], [
  ("lease_flat12.pdf", "Residential rent agreement. The tenant shall pay monthly rent and a refundable security deposit for the flat. Term eleven months."),
  ("brochure.pdf", "3 BHK apartments, carpet area 1450 sq ft, clubhouse, covered parking, possession in December, floor plans and price list."),
  ("inspection.pdf", "Home inspection report. Roof condition, foundation, plumbing, electrical panel, recommended repairs before closing the sale.")]),
 ("code", ["programming", "code", "software", "development", "python"], [
  ("scraper.py", "import requests\nfrom bs4 import BeautifulSoup\n\ndef fetch(url):\n    return BeautifulSoup(requests.get(url).text)\n"),
  ("git-cheatsheet.pdf", "Git commands. git rebase, git cherry-pick, git stash, resolving merge conflicts, undoing commits, branches and remotes."),
  ("api_design.md", "REST API guidelines. Resource naming, status codes, pagination, versioning, error format, authentication with bearer tokens.")]),
 ("wedding", ["wedding", "event"], [
  ("guests.xlsx", "Wedding guest list. Bride's side, groom's side, RSVP, plus one, meal preference, table number."),
  ("venue.pdf", "Banquet hall quotation for wedding reception, 250 guests, stage decoration, catering per plate, advance payment."),
  ("invite_text.docx", "Together with their families, Meera and Arjun invite you to celebrate their marriage. Ceremony at 10 am, lunch to follow.")]),
],
"test": [
 ("invoices", ["invoice", "bill", "receipt", "purchase", "expense", "finance"], [
  ("INV-2231.pdf", "Tax invoice. Bill to: Northwind Traders. Item: web hosting, quantity 12. Subtotal, GST 18%, total amount due, payment within 30 days."),
  ("IMG_8841.jpg", "GREEN GROCER. Receipt no 5521. Milk 2.40 Bread 1.90 Apples 3.10 TOTAL 7.40 CASH 10.00 CHANGE 2.60 Thank you"),
  ("acme_march.pdf", "Invoice for consulting services rendered in March. 40 hours at agreed rate. Amount payable by bank transfer. Due date 15 April.")]),
 ("bank", ["bank", "finance", "statement"], [
  ("stmt_mar.pdf", "Savings account statement for March. Opening balance, withdrawals, deposits, closing balance. ATM withdrawal, UPI transfer, interest credited."),
  ("8832.csv", "date,description,debit,credit,balance\n01/03,SALARY CREDIT,,5000,7200\n03/03,CARD PAYMENT,120,,7080\n05/03,DIRECT DEBIT,60,,7020"),
  ("kyc_letter.pdf", "Dear customer, your bank account requires a KYC update. Visit your nearest branch to keep your savings account active.")]),
 ("invest", ["invest", "stock", "mutual fund", "finance", "portfolio"], [
  ("folio.pdf", "Consolidated account statement for mutual fund holdings. Units, NAV, SIP instalments, current value, XIRR."),
  ("trades.xlsx", "Trade log. Ticker, buy price, sell price, quantity, brokerage, realised profit and loss, holding period."),
  ("q2note.pdf", "Equity research note. We reiterate our buy rating with a raised price target. Earnings beat estimates; valuation at 18x forward earnings.")]),
 ("payslip", ["pay", "salary", "income", "employment"], [
  ("april.pdf", "Payslip for April. Basic pay, house rent allowance, provident fund, professional tax, net pay credited to your account."),
  ("stub_0531.pdf", "Earnings statement. Regular hours 80, overtime 4, federal withholding, year to date gross, net pay."),
  ("increment.pdf", "Salary revision letter. We are pleased to revise your annual compensation effective 1 April. Fixed pay and variable pay breakup.")]),
 ("manuals", ["manual", "warrant", "appliance", "guide", "instruction"], [
  ("WM-700.pdf", "Washing machine user manual. Installation, levelling the feet, wash programmes, error codes, cleaning the drain filter."),
  ("quickstart.pdf", "Wireless router quick start guide. Connect the power adapter, plug in the cable, open the setup page, reset button."),
  ("fridge_warranty.pdf", "Warranty card. This refrigerator is covered for 1 year and the compressor for 10 years from the date of purchase.")]),
 ("physics", ["physics", "science"], [
  ("ps4.pdf", "Problem set 4. A block slides down a frictionless incline. Find the acceleration and normal force. Conservation of momentum in collisions."),
  ("optics lab.docx", "Lab report: measuring the wavelength of laser light with a diffraction grating. Fringe spacing, uncertainty, results."),
  ("qm_intro.pptx", "The Schrodinger equation. Wave functions, operators, the infinite square well, energy eigenvalues, Heisenberg uncertainty.")]),
 ("math", ["math", "statistic", "calculus", "algebra"], [
  ("hw2.pdf", "Homework 2. Compute the eigenvalues and eigenvectors of the matrix. Show that the set of vectors is linearly independent."),
  ("integrals.pdf", "Techniques of integration: substitution, integration by parts, partial fractions, improper integrals, worked examples."),
  ("probability.pptx", "Random variables, expectation and variance, Bayes theorem, binomial and normal distributions, central limit theorem.")]),
 ("history", ["history"], [
  ("essay2.docx", "The causes of the First World War. Alliance systems, militarism, the assassination in Sarajevo, and the July Crisis."),
  ("mughal.pptx", "The Mughal Empire: Akbar's administration, mansabdari system, architecture under Shah Jahan, decline after Aurangzeb."),
  ("reading.pdf", "Life in ancient Rome. The Republic, the Senate, Julius Caesar, and the transition to Empire under Augustus.")]),
 ("marketing", ["market", "business", "sales", "social media"], [
  ("q3 campaign.pptx", "Q3 campaign plan. Target audience, channel mix, paid social budget, conversion funnel, cost per acquisition, brand message."),
  ("seo.xlsx", "Keyword research. Search volume, difficulty, current ranking, landing page, backlinks, click-through rate."),
  ("calendar.docx", "Social media content calendar. Instagram reels Monday, newsletter Wednesday, influencer post Friday, hashtags and captions.")]),
 ("meeting", ["meeting", "project", "work", "planning"], [
  ("notes_0412.docx", "Minutes of the weekly team meeting. Attendees, agenda, decisions, action items with owners, next meeting Thursday."),
  ("standup.txt", "Standup notes. Yesterday: finished login page. Today: review pull requests. Blockers: waiting for design approval."),
  ("kickoff.pptx", "Project kickoff. Scope, milestones, roles and responsibilities, risks, communication plan, timeline.")]),
 ("gardening", ["garden", "plant"], [
  ("spring.pdf", "Vegetable planting calendar. Start tomato seeds indoors, harden off seedlings, compost, spacing, and watering schedule."),
  ("roses.docx", "How to prune roses. Cut above an outward-facing bud, remove dead canes, feed in spring, treat black spot."),
  ("soil.txt", "Soil test results and advice. pH 6.2, add lime, raise organic matter, mulch beds, rotate beans and brassicas.")]),
 ("vehicle", ["vehicle", "car", "auto", "motor"], [
  ("service_0921.pdf", "Car service job card. Odometer 42,310 km. Engine oil and filter replaced, brake pads 60 percent, wheel alignment done."),
  ("rc_copy.pdf", "Vehicle registration details. Hatchback, petrol, chassis and engine number, registration validity, hypothecation."),
  ("puc.pdf", "Pollution under control certificate. Vehicle emission test passed. Carbon monoxide level within limits. Valid for 6 months.")]),
 ("utilities", ["utilit", "electric", "bill", "household", "energy"], [
  ("bill_june.pdf", "Electricity bill. Units consumed 312 kWh, previous reading, present reading, energy charge, fixed charge, amount payable."),
  ("water.pdf", "Water and sewerage charges for the quarter. Meter reading, consumption in cubic metres, standing charge."),
  ("broadband.pdf", "Your fibre broadband bill. Plan 200 Mbps unlimited, monthly rental, router rental, total due.")]),
 ("novel", ["book", "fiction", "novel", "stor", "writing", "literature"], [
  ("chapter one.docx", "Chapter One. The rain had not stopped for nine days when Elena found the key beneath the floorboards of the lighthouse."),
  ("the_orchard.epub", "The Orchard, a novel. Part One. Thomas returned to the village at dusk, carrying nothing but his brother's coat."),
  ("draft short story.txt", "Nobody on the ship believed the captain had seen a whale that could sing. Mara did, and she wrote it all down.")]),
],
"final": [
 ("ml", ["machine learning", "deep learning", "ml", "artificial intelligence", "ai"], [
  ("cs229_l5.pptx", "Support vector machines. Maximum margin classifier, kernel trick, slack variables, hinge loss, support vectors."),
  ("rl notes.pdf", "Reinforcement learning. Markov decision process, Q-learning, policy gradient, exploration versus exploitation, reward."),
  ("kmeans.pptx", "Clustering. K-means algorithm, choosing k with the elbow method, hierarchical clustering, silhouette score.")]),
 ("insurance", ["insurance"], [
  ("doc_5521.pdf", "Claim form for reimbursement. Policyholder name, policy number, hospital name, claim amount, declaration by the insured."),
  ("home cover.pdf", "Household contents policy schedule. Buildings cover, accidental damage, excess, premium and period of insurance."),
  ("travel_cover.pdf", "Overseas travel insurance certificate. Emergency medical cover, trip cancellation, lost baggage, assistance helpline.")]),
 ("biology", ["biology", "science"], [
  ("cell.pptx", "Cell structure. Mitochondria, ribosomes, the endoplasmic reticulum, membrane transport and osmosis."),
  ("genetics hw.docx", "Punnett squares for a dihybrid cross. Dominant and recessive alleles, genotype ratios, Mendel's laws."),
  ("ecology.pdf", "Food webs and trophic levels. Energy flow, keystone species, population growth curves, nutrient cycles.")]),
 ("chemistry", ["chemistry", "science"], [
  ("titration.docx", "Titration lab. Concentration of hydrochloric acid found by neutralisation with sodium hydroxide, phenolphthalein indicator."),
  ("organic1.pptx", "Alkanes, alkenes and alkynes. Functional groups, nomenclature, substitution and elimination reactions."),
  ("bonding.pdf", "Ionic, covalent and metallic bonding. Electronegativity, Lewis structures, VSEPR shapes, polarity of molecules.")]),
 ("economics", ["economic", "finance", "business"], [
  ("econ101.pptx", "Supply and demand. Market equilibrium, price elasticity, consumer surplus, effects of a tax on a market."),
  ("macro.pdf", "Gross domestic product, inflation, unemployment, fiscal policy, central bank interest rates, the business cycle."),
  ("game.pdf", "Oligopoly and strategic behaviour. Nash equilibrium, the prisoner's dilemma, dominant strategies, collusion.")]),
 ("certificates", ["certific", "achievement", "award", "education", "training", "course"], [
  ("cert_aws.pdf", "This is to certify that the candidate has successfully completed the Cloud Practitioner course and passed the examination."),
  ("award.pdf", "Certificate of achievement awarded for first place in the inter-school debate competition."),
  ("firstaid.pdf", "Certificate of completion. First aid and CPR training, 8 hours, valid for two years.")]),
 ("photography", ["photo", "camera"], [
  ("exposure.pdf", "The exposure triangle. Aperture, shutter speed and ISO explained, with sample settings for portraits and landscapes."),
  ("lightroom.docx", "Editing workflow: cull, correct white balance, adjust tone curve, local masks, export settings for print."),
  ("lens.txt", "Choosing a lens. Prime versus zoom, focal length, crop factor, depth of field, image stabilisation.")]),
 ("parenting", ["parent", "child", "school", "kid", "family", "baby", "education"], [
  ("ptm.docx", "Parent teacher meeting. Dear parents, your child's progress will be discussed. Please collect the report card."),
  ("sleep.pdf", "Helping your toddler sleep. Bedtime routine, naps, night waking, and gentle settling methods."),
  ("fees.pdf", "School fee circular for the new term. Tuition fee, transport fee, uniform, last date for payment.")]),
 ("design", ["design", "brand"], [
  ("styleguide.pdf", "Brand guidelines. Logo clear space, colour palette, typography scale, tone of voice, incorrect usage."),
  ("ux.pptx", "User interface design principles. Visual hierarchy, spacing, contrast, affordances, wireframes and prototypes."),
  ("posters.docx", "Poster layout ideas. Grid systems, type pairing, focal point, print bleed and paper size.")]),
 ("pets", ["pet", "dog", "cat", "vet", "animal"], [
  ("vax.pdf", "Veterinary clinic. Vaccination record for Bruno, labrador. Rabies, distemper, next booster due in March."),
  ("puppy.docx", "Puppy training plan. Crate training, sit and stay, leash walking, treats, socialisation with other dogs."),
  ("catfood.pdf", "Feeding guide for indoor cats. Portions by weight, wet and dry food, hydration, foods to avoid.")]),
 ("jobletters", ["job", "employment", "career", "offer", "work", "hr"], [
  ("offer.pdf", "Offer of employment. We are delighted to offer you the position of analyst. Start date, probation period, notice period."),
  ("cover.docx", "Dear hiring manager, I am writing to apply for the data analyst role advertised on your website."),
  ("relieving.pdf", "Relieving letter. This confirms that you have been relieved from your duties at the close of business. We wish you well.")]),
 ("utilities", ["utilit", "electric", "bill", "household", "energy", "gas"], [
  ("gas_may.pdf", "Piped gas bill. Standard cubic metres consumed, meter reading, gas charges, due date, safety tips."),
  ("power_aug.pdf", "Your electricity statement. Usage this month compared with last month, tariff, meter number, amount due."),
  ("mobile.pdf", "Mobile phone bill. Monthly plan, data used, roaming charges, calls, total payable this month.")]),
],
}
