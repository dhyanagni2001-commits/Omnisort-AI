"""Made-up household papers with known answers, hidden among the real files during the test.

Each paper: file name, text, and the date that should be noticed (or None).
"""

PAPERS = [
    ("car policy.txt", "Harbor Mutual Insurance. Private car policy schedule. Policyholder: R. Moreno. Vehicle: blue Toyota Corolla hatchback, registration KTR 482. Cover type: comprehensive. Period of insurance: from 15 March 2027 to 14 March 2028, both dates inclusive. Compulsory excess: 350 dollars for each claim. Windscreen claims carry an excess of 75 dollars. Claims helpline open day and night.", ("expires", "2028-03-14")),
    ("fridge warranty.txt", "Polar Home Appliances. Certificate of limited warranty. Model FR-620 frost-free refrigerator. Purchased on 8 January 2027 at Baker Street Electricals. This warranty covers parts and labour and is valid until 8 January 2030. The compressor is covered for ten years from the date of purchase. Damage from power surges is not covered.", ("expires", "2030-01-08")),
    ("apartment.txt", "Residential lease agreement between Elm Court Properties (landlord) and the tenant for flat 7, 22 Elm Court. Term: twelve months, beginning 1 February 2027 and ending 31 January 2028. Monthly rent is 1,450 dollars, payable on the first day of each month. Security deposit: 2,900 dollars. The tenant may keep one cat. Either side must give sixty days written notice before leaving.", ("expires", "2028-01-31")),
    ("internet bill.txt", "Brightline Broadband. Bill for January 2027. Plan: Fibre 500. Monthly charge 59.00. Router rental 5.00. Total amount 64.00 dollars. Payment due by 25 January 2027. Late payments carry a fee of 10 dollars.", ("payment due", "2027-01-25")),
    ("gym.txt", "Northside Fitness membership confirmation. Member number 20871. Your annual membership renews automatically on 3 September 2027 at 420 dollars. To cancel, write to us at least 30 days before the renewal date. Opening hours: 6 am to 11 pm on weekdays, 8 am to 8 pm at weekends.", ("renews", "2027-09-03")),
    ("vaccination.txt", "Riverside Veterinary Clinic. Vaccination record for Biscuit, a three-year-old beagle. Rabies vaccine given on 10 May 2026. Rabies certificate valid until 10 May 2029. Weight 11.2 kg. No allergies recorded. Vet: Dr Lena Okafor.", ("expires", "2029-05-10")),
    ("boiler.txt", "Greenway Heating. Service report for the gas boiler at 22 Elm Court. Pressure was low and was raised to 1.4 bar. The expansion vessel was recharged and a worn seal on the pump was replaced. Engineer: Tomas Reyes. Work took two hours. The engineer recommends cleaning the filter once a year.", None),
    ("trip.txt", "Itinerary for our trip to Lisbon. Fly out with Fjord Air on 12 June 2027 at 07:40, seat 14C. Staying at Hotel Miradouro for five nights. Walking food tour on 14 June 2027. Return flight on 17 June 2027.", None),
    ("course.txt", "Evening pottery course at the Canal Arts Centre. Classes are held every Tuesday from 7 September 2027 to 14 December 2027. The fee is 310 dollars and includes clay and firing. Bring an apron. The tutor is Ines Marchetti.", None),
    ("passport renewal guide.txt", "How to renew a passport. An article for travellers. Most countries want a passport to be valid for six months after arrival. For example, a passport that expires on 1 March 2028 should be renewed before September 2027. Allow ten weeks for processing in summer.", None),
    ("team notes.txt", "Meeting notes, product team. Present: Asha, Bruno, Mei. The beta opens on 4 May 2027. Bruno will write the help pages. Mei found that the export button fails with files over 2 GB. Next meeting on 20 April 2027.", None),
    ("water filter.txt", "AquaPure under-sink filter. Quick guide. Change the carbon cartridge every six months or after 3,000 litres. The part number of the cartridge is AP-114. Turn off the cold water before you open the housing. Run the tap for five minutes after changing it.", None),
]

# Question, words that must all appear in the answer (None: the files do not say), and the paper.
QUESTIONS = [
    ("When does my car insurance end?", ["14 march 2028|march 14, 2028|2028-03-14"], "car policy.txt"),
    ("How much is the excess for a windscreen claim?", ["75"], "car policy.txt"),
    ("What is the registration of my car?", ["ktr 482"], "car policy.txt"),
    ("Until when is the fridge under warranty?", ["2030"], "fridge warranty.txt"),
    ("Where did I buy the refrigerator?", ["baker street"], "fridge warranty.txt"),
    ("How much rent do I pay each month?", ["1,450|1450"], "apartment.txt"),
    ("Am I allowed to have a pet in the apartment?", ["cat"], "apartment.txt"),
    ("How much notice do I have to give before moving out?", ["sixty|60"], "apartment.txt"),
    ("How much was the deposit for the flat?", ["2,900|2900"], "apartment.txt"),
    ("What do I owe for internet in January?", ["64"], "internet bill.txt"),
    ("When does my gym membership renew?", ["september"], "gym.txt"),
    ("What time does the gym close on Saturday?", ["8"], "gym.txt"),
    ("How heavy is Biscuit?", ["11.2"], "vaccination.txt"),
    ("Who is our vet?", ["okafor"], "vaccination.txt"),
    ("What was repaired on the boiler?", ["seal|vessel|pump"], "boiler.txt"),
    ("Which seat do I have on the flight to Lisbon?", ["14c"], "trip.txt"),
    ("Where are we staying in Lisbon?", ["miradouro"], "trip.txt"),
    ("How much does the pottery class cost?", ["310"], "course.txt"),
    ("Who is writing the help pages?", ["bruno"], "team notes.txt"),
    ("Which cartridge does the water filter need?", ["ap-114"], "water filter.txt"),
    ("What is my blood type?", None, None),
    ("When is my dentist appointment?", None, None),
    ("How much did I pay for the sofa?", None, None),
    ("What is the wifi password?", None, None),
    ("What colour is my bicycle?", None, None),
    ("Who is my daughter's maths teacher?", None, None),
    ("What is the mileage of my car?", None, None),
    ("When does my life insurance end?", None, None),
    ("How much is the parking fee at the gym?", None, None),
    ("What is the name of our cat?", None, None),
]
