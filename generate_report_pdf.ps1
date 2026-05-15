$out = "C:\Users\Jaiharish D\Documents\New project\Random_Forest_Model_Formulation_Report.pdf"
$lines = @(
  "Random Forest Model Formula and Decision Logic",
  "",
  "In this project, dropout prediction is performed using a Random Forest Classifier.",
  "Random Forest does not produce one single linear equation; instead, it combines",
  "predictions from multiple decision trees.",
  "",
  "1. Node Splitting Criterion (Gini Impurity)",
  "Each decision tree split is selected using Gini impurity:",
  "Gini(t) = 1 - sum(p_i^2), i = 1 to C",
  "where t is the node, C is number of classes, and p_i is class proportion in node t.",
  "",
  "A split is chosen to maximize impurity reduction:",
  "Delta Gini = Gini(parent) - [(N_L/N)Gini(left) + (N_R/N)Gini(right)]",
  "where N is parent samples, and N_L/N_R are child samples.",
  "",
  "2. Random Forest Ensemble Prediction",
  "If B trees are trained, each tree gives dropout probability P_b(y=1|x).",
  "Final probability:",
  "P_hat(y=1|x) = (1/B) * sum(P_b(y=1|x)), b = 1 to B",
  "",
  "Final class label:",
  "y_hat = 1 if P_hat(y=1|x) >= 0.5, else y_hat = 0",
  "",
  "3. Risk Level Mapping Used in This Project",
  "High Risk:   P_hat(y=1|x) >= 0.66",
  "Medium Risk: 0.33 <= P_hat(y=1|x) < 0.66",
  "Low Risk:    P_hat(y=1|x) < 0.33",
  "",
  "4. Features Used",
  "- Attendance",
  "- Marks",
  "- Fee Status (categorical feature encoding)",
  "",
  "This formulation improves robustness by aggregating multiple trees and reducing",
  "overfitting compared to a single decision tree."
)

function Escape-PdfText([string]$text) {
  return $text.Replace('\', '\\').Replace('(', '\(').Replace(')', '\)')
}

$contentLines = New-Object System.Collections.Generic.List[string]
$contentLines.Add("BT")
$contentLines.Add("/F1 11 Tf")
$contentLines.Add("50 790 Td")
$contentLines.Add("14 TL")

for ($i = 0; $i -lt $lines.Count; $i++) {
  if ($i -gt 0) {
    $contentLines.Add("T*")
  }
  $contentLines.Add("(" + (Escape-PdfText $lines[$i]) + ") Tj")
}

$contentLines.Add("ET")
$enc = [System.Text.Encoding]::GetEncoding("iso-8859-1")
$content = $enc.GetBytes(($contentLines -join "`n"))

$objects = @(
  "<< /Type /Catalog /Pages 2 0 R >>",
  "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
  "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
  "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
)

$ms = New-Object System.IO.MemoryStream
$writer = New-Object System.IO.BinaryWriter($ms, $enc)
$writer.Write($enc.GetBytes("%PDF-1.4`n"))

$offsets = New-Object System.Collections.Generic.List[int]
$offsets.Add(0)

for ($i = 0; $i -lt $objects.Count; $i++) {
  $offsets.Add([int]$ms.Position)
  $writer.Write($enc.GetBytes(($i + 1).ToString() + " 0 obj`n"))
  $writer.Write($enc.GetBytes($objects[$i] + "`n"))
  $writer.Write($enc.GetBytes("endobj`n"))
}

$offsets.Add([int]$ms.Position)
$writer.Write($enc.GetBytes("5 0 obj`n"))
$writer.Write($enc.GetBytes("<< /Length " + $content.Length + " >>`nstream`n"))
$writer.Write($content)
$writer.Write($enc.GetBytes("`nendstream`nendobj`n"))

$xrefStart = [int]$ms.Position
$writer.Write($enc.GetBytes("xref`n0 6`n"))
$writer.Write($enc.GetBytes("0000000000 65535 f `n"))

for ($i = 1; $i -lt $offsets.Count; $i++) {
  $writer.Write($enc.GetBytes(($offsets[$i].ToString("D10")) + " 00000 n `n"))
}

$writer.Write($enc.GetBytes("trailer`n<< /Size 6 /Root 1 0 R >>`n"))
$writer.Write($enc.GetBytes("startxref`n" + $xrefStart + "`n%%EOF`n"))

[System.IO.File]::WriteAllBytes($out, $ms.ToArray())
$writer.Dispose()
$ms.Dispose()

Write-Output $out
