/** Field positions are fractions of the page width and height. */
export type Suggested = [label: string, type: string, left: number, top: number, width: number, height: number];

export type OwnForm = {
  name: string;
  title: string;
  image: string;
  width: number;
  height: number;
  /** How much blank page is above the printed title. */
  cut: number;
  fields: Suggested[];
  /** What Tally read from the filled form, in the same field order. */
  read?: string[];
};

export const FIELD_TYPES: Record<string, string> = {
  name: 'Name', integer: 'Count', date: 'Date', phone: 'Phone', address: 'Address', free_text: 'Text',
  zip: 'ZIP code', email: 'Email', checkbox: 'Checkbox', digits: 'Number or ID',
};

const volunteer: Suggested[] = [['Date', 'date', 0.7454, 0.0323, 0.2023, 0.0476]];
[0.1765, 0.2318, 0.2877, 0.3429, 0.3988, 0.4541, 0.51, 0.5653].forEach((top, row) => {
  ([['Volunteer name', 'name', 0.0527, 0.2732], ['Phone', 'phone', 0.3309, 0.1968], ['Team', 'free_text', 0.5327, 0.1718], ['Hours', 'integer', 0.7096, 0.1086], ['Badge ID', 'digits', 0.8232, 0.1241]] as const)
    .forEach(([label, type, left, width]) => volunteer.push([`${label} (row ${row + 1})`, type, left, top, width, 0.0491]));
});

export const OWN_FORMS: OwnForm[] = [
  {
    name: 'Riverside Youth Soccer Registration', title: 'Riverside Youth Soccer Registration', image: '/examples/blank-soccer.webp', width: 1360, height: 1760, cut: 0.083,
    read: ['Noah Brandt', '15', '4/22/2015', '305-6001', '418 Birch Ln', 'Cedar Falls', '85467', '', 'unchecked', 'checked', 'checked', 'unchecked', 'Peeniets', 'Dana BrandT', '9/30'],
    fields: [
    ['Player name', 'name', 0.2294, 0.1186, 0.3594, 0.0364],
    ['Age', 'integer', 0.6623, 0.1186, 0.1065, 0.0364],
    ['Date of birth', 'date', 0.2294, 0.1627, 0.2124, 0.0364],
    ['Home phone', 'phone', 0.5971, 0.1627, 0.2859, 0.0364],
    ['Street address', 'address', 0.2424, 0.2068, 0.6406, 0.0368],
    ['City', 'free_text', 0.1606, 0.2509, 0.3306, 0.0368],
    ['ZIP code', 'zip', 0.6182, 0.2509, 0.1506, 0.0368],
    ['Email', 'email', 0.1735, 0.2954, 0.4806, 0.0364],
    ['Goalkeeper', 'checkbox', 0.1177, 0.3941, 0.0176, 0.0136],
    ['Defense', 'checkbox', 0.2941, 0.3941, 0.0176, 0.0136],
    ['Midfield', 'checkbox', 0.4577, 0.3941, 0.0176, 0.0136],
    ['Forward', 'checkbox', 0.6212, 0.3941, 0.0176, 0.0136],
    ['Allergies or medical notes', 'free_text', 0.1182, 0.4529, 0.7647, 0.0785],
    ['Parent or guardian signature', 'name', 0.1182, 0.5959, 0.4218, 0.0364],
    ['Date signed', 'date', 0.6047, 0.5959, 0.2459, 0.0364]
    ],
  },
  {
    name: 'Harbor Clinic New Patient Record', title: 'Harbor Clinic New Patient Record', image: '/examples/blank-clinic.webp', width: 1360, height: 1760, cut: 0.07,
    fields: [
    ['Last name', 'name', 0.0682, 0.1145, 0.4188, 0.0296],
    ['First name', 'name', 0.4935, 0.1145, 0.4382, 0.0296],
    ['Mailing address', 'address', 0.0682, 0.1599, 0.5824, 0.0296],
    ['Phone number', 'phone', 0.6565, 0.1599, 0.2753, 0.0296],
    ['Date of birth', 'date', 0.0682, 0.2054, 0.2882, 0.0296],
    ['Patient ID', 'digits', 0.3624, 0.2054, 0.2882, 0.0296],
    ['Number in household', 'integer', 0.6565, 0.2054, 0.2753, 0.0296],
    ['ZIP code', 'zip', 0.15, 0.2623, 0.1412, 0.0232],
    ['Private', 'checkbox', 0.0659, 0.3436, 0.0188, 0.0146],
    ['Medicare', 'checkbox', 0.2453, 0.3436, 0.0194, 0.0146],
    ['Medicaid', 'checkbox', 0.4253, 0.3436, 0.0188, 0.0146],
    ['None', 'checkbox', 0.6047, 0.3436, 0.0194, 0.0146],
    ['Reason for visit', 'free_text', 0.0682, 0.4061, 0.8635, 0.0966]
    ],
  },
  { name: 'Volunteer Hours Log', title: 'Volunteer Hours Log', image: '/examples/blank-volunteer.webp', width: 1600, height: 1236, cut: 0, fields: volunteer },
  {
    name: 'Equipment Loan', title: 'Equipment Loan', image: '/examples/blank-equipment.webp', width: 1360, height: 1760, cut: 0.085,
    fields: [
    ['Borrower', 'name', 0.2288, 0.1465, 0.4248, 0.0253],
    ['Student ID', 'digits', 0.2288, 0.1907, 0.4248, 0.0253],
    ['Loan date', 'date', 0.2288, 0.2349, 0.4248, 0.0253],
    ['Phone', 'phone', 0.2288, 0.279, 0.4248, 0.0253],
    ['Camera', 'checkbox', 0.098, 0.3409, 0.0229, 0.0177],
    ['Tripod', 'checkbox', 0.2941, 0.3409, 0.0229, 0.0177]
    ],
  },
];
