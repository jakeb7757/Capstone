Lab5Train<-read.csv(file.choose(), header=T, stringsAsFactors = T)
Lab5Predict<-read.csv(file.choose(), header=T, stringsAsFactors = T)
#change the value "abstain" to "n" to make the variable binomial
Lab5Train$education.spending[Lab5Train$education.spending=="abstain"]<-"n"
LogModel<-glm(education.spending ~ ., family = "binomial", data=Lab5Train)
#view the logistic regression model
summary(LogModel)
# use the LR model to make prediction
Lab5ScoreLR<-predict(LogModel, Lab5Predict, type="response")
# view the prediction: Round all those predicted probabilities to the third decimal place
round(Lab5ScoreLR, 3)
#check if each predicted probability of greater than 0.5
Lab5ScoreLR>0.5
#count how many of them are predicted as y
sum(Lab5ScoreLR>0.5)