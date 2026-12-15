import { bboxToPercent, formatBytes, formatValue, isBusy, methodLabel, shortHash } from "./format";

describe("bboxToPercent", () => {
  it("converts PDF points to percentages of the page", () => {
    // A4 page 595 x 842 pt; a box from (59.5, 84.2) to (297.5, 421)
    expect(bboxToPercent([59.5, 84.2, 297.5, 421], 595, 842)).toEqual({
      left: "10.000%",
      top: "10.000%",
      width: "40.000%",
      height: "40.000%",
    });
  });

  it("covers the whole page for a full-page box", () => {
    expect(bboxToPercent([0, 0, 595, 842], 595, 842)).toEqual({
      left: "0.000%",
      top: "0.000%",
      width: "100.000%",
      height: "100.000%",
    });
  });
});

describe("formatting helpers", () => {
  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });

  it("shortens hashes but keeps both ends", () => {
    const hash = "abcdef1234567890".repeat(4);
    expect(shortHash(hash)).toBe("abcdef12…567890");
  });

  it("knows which statuses are still in progress", () => {
    expect(isBusy("registered")).toBe(true);
    expect(isBusy("extracting")).toBe(true);
    expect(isBusy("extracted")).toBe(false);
    expect(isBusy("failed")).toBe(false);
  });
});

describe("formatValue", () => {
  const base = { value_text: null, normalized_unit: null, validation_status: "valid" };

  it("shows money in crore with Indian digit grouping and exact digits", () => {
    expect(formatValue({ ...base, value_decimal: "255360.9100000000", normalized_unit: "INR_crore" })).toBe("₹ 2,55,360.91 crore");
    expect(formatValue({ ...base, value_decimal: "123.4500000000", normalized_unit: "INR_crore" })).toBe("₹ 123.45 crore");
  });

  it("keeps the sign of a loss", () => {
    expect(formatValue({ ...base, value_decimal: "-9.8760000000", normalized_unit: "INR_crore" })).toBe("₹ -9.876 crore");
  });

  it("never rounds: long decimals keep every digit", () => {
    expect(formatValue({ ...base, value_decimal: "17.5020000000", normalized_unit: "percent" })).toBe("17.502%");
  });

  it("formats prices, multiples and share counts", () => {
    expect(formatValue({ ...base, value_decimal: "500.0000000000", normalized_unit: "INR_per_share" })).toBe("₹ 500");
    expect(formatValue({ ...base, value_decimal: "25.4300000000", normalized_unit: "times" })).toBe("25.43x");
    expect(formatValue({ ...base, value_decimal: "5010000.0000000000", normalized_unit: "shares" })).toBe("50,10,000 shares");
  });

  it("shows text and dates as they are, and a blank as blank", () => {
    expect(formatValue({ ...base, value_decimal: null, value_text: "Stable" })).toBe("Stable");
    expect(formatValue({ ...base, value_decimal: null, value_text: null })).toBe("-");
    expect(formatValue({ ...base, value_decimal: null, validation_status: "placeholder" })).toBe("blank in this document");
  });
});

describe("methodLabel", () => {
  it("says how a value was read, with OCR confidence where there is one", () => {
    expect(methodLabel("native_text")).toBe("PDF text layer");
    expect(methodLabel("ocr", 0.9234)).toBe("OCR · 92.3%");
    expect(methodLabel("vision_llm")).toBe("Vision model (needs review)");
    expect(methodLabel("something_new")).toBe("something new");
  });
});
