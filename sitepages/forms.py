from django import forms


class InquiryForm(forms.Form):
    name = forms.CharField(label="نام", max_length=80)
    email = forms.EmailField(label="ایمیل", required=False)
    phone = forms.CharField(label="تلفن", max_length=32, required=False)
    message = forms.CharField(label="پیام", widget=forms.Textarea(attrs={"rows": 5}), max_length=4000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "field")
